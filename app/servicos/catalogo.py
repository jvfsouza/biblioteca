"""OperaÃ§Ãµes no banco 1 (catÃ¡logo). Nunca acessa o banco de arquivos."""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.bancos import Bancos
from app.bancos.catalogo import (Autor, Categoria, Livro, Tag, livro_autor, livro_categoria,
                                 livro_tag)
from app.servicos.paginacao import Pagina, normalizar_paginacao
from app.util import agora, limpar_isbn, normalizar, novo_id

ORDENS = {
    "titulo": Livro.ordem_titulo,
    "autor": Livro.ordem_autor,
    "ano": Livro.ano,
    "criado_em": Livro.criado_em,
    "excluido_em": Livro.excluido_em,
}


class LivroNaoEncontrado(Exception):
    pass


@dataclass
class DadosLivro:
    titulo: str
    subtitulo: str | None = None
    autores: list[str] = field(default_factory=list)
    categorias: list[str] = field(default_factory=list)
    isbn: str | None = None
    ano: int | None = None
    editora: str | None = None
    idioma: str | None = None
    sinopse: str | None = None
    capa_url: str | None = None
    # None = manter as tags atuais (ex.: edição de metadados que não mexe em tags)
    tags: list[str] | None = None


@dataclass
class FiltrosLivros:
    q: str | None = None
    autor: str | None = None
    categoria: str | None = None
    tag: str | None = None
    idioma: str | None = None
    formato: str | None = None
    ano_min: int | None = None
    ano_max: int | None = None
    sem_arquivo: bool = False
    excluidos: bool = False  # True = lixeira
    ordem: str = "criado_em"
    direcao: str = "desc"


def _limpar(s: str | None) -> str | None:
    if s is None:
        return None
    s = s.strip()
    return s or None


def _lista_nomes(nomes: list[str]) -> list[str]:
    vistos, saida = set(), []
    for n in nomes:
        n = " ".join((n or "").split())
        if n and normalizar(n) not in vistos:
            vistos.add(normalizar(n))
            saida.append(n)
    return saida


class CatalogoService:
    def __init__(self, bancos: Bancos):
        self.bancos = bancos

    # ---------- auxiliares ----------
    def _autor(self, s: Session, nome: str) -> Autor:
        chave = normalizar(nome)
        autor = s.scalar(select(Autor).where(Autor.nome_busca == chave))
        if not autor:
            autor = Autor(nome=nome, nome_busca=chave)
            s.add(autor)
            s.flush()
        return autor

    def _categoria(self, s: Session, nome: str) -> Categoria:
        chave = normalizar(nome)
        cat = s.scalar(select(Categoria).where(Categoria.nome_busca == chave))
        if not cat:
            cat = Categoria(nome=nome, nome_busca=chave)
            s.add(cat)
            s.flush()
        return cat

    def _definir_autores(self, s: Session, livro: Livro, nomes: list[str]) -> None:
        livro.autores = []
        s.flush()
        for i, nome in enumerate(_lista_nomes(nomes)):
            autor = self._autor(s, nome)
            s.execute(livro_autor.insert().values(livro_id=livro.id, autor_id=autor.id, ordem=i))
        s.flush()
        s.refresh(livro, ["autores"])

    def _aplicar(self, s: Session, livro: Livro, d: DadosLivro) -> None:
        titulo = _limpar(d.titulo)
        if not titulo:
            raise ValueError("O tÃ­tulo Ã© obrigatÃ³rio.")
        livro.titulo = titulo
        livro.subtitulo = _limpar(d.subtitulo)
        livro.isbn = limpar_isbn(d.isbn)
        livro.ano = d.ano
        livro.editora = _limpar(d.editora)
        livro.idioma = (_limpar(d.idioma) or None) and d.idioma.strip().lower()[:20]
        livro.sinopse = _limpar(d.sinopse)
        livro.capa_url = _limpar(d.capa_url)
        self._definir_autores(s, livro, d.autores)
        livro.categorias = [self._categoria(s, n) for n in _lista_nomes(d.categorias)]
        if d.tags is not None:
            livro.tags = [self._tag(s, n) for n in _lista_nomes(d.tags)]
        livro.atualizar_campos_busca()

    def _tag(self, s: Session, nome: str) -> Tag:
        nome = nome.strip()[:60]
        chave = normalizar(nome)
        tag = s.scalar(select(Tag).where(Tag.nome_busca == chave))
        if not tag:
            tag = Tag(nome=nome, nome_busca=chave)
            s.add(tag)
            s.flush()
        return tag

    def adicionar_tags(self, livro_id: str, nomes: list[str]) -> Livro:
        with self.bancos.sessao_catalogo() as s:
            livro = self._obter(s, livro_id)
            atuais = {t.nome_busca for t in livro.tags}
            for n in _lista_nomes(nomes):
                if normalizar(n) not in atuais:
                    livro.tags.append(self._tag(s, n))
                    atuais.add(normalizar(n))
            livro.atualizar_campos_busca()
            s.commit()
            return self._carregar(s, livro.id)

    def remover_tag(self, livro_id: str, tag_id: int) -> Livro:
        with self.bancos.sessao_catalogo() as s:
            livro = self._obter(s, livro_id)
            livro.tags = [t for t in livro.tags if t.id != tag_id]
            livro.atualizar_campos_busca()
            s.commit()
            return self._carregar(s, livro.id)

    def todas_tags(self) -> list[Tag]:
        with self.bancos.sessao_catalogo() as s:
            return list(s.scalars(select(Tag).order_by(Tag.nome_busca)))

    def listar_tags(self, q: str | None = None, pagina: int | None = 1,
                    por_pagina: int | None = None) -> Pagina[tuple[Tag, int]]:
        return self._listar_termos(Tag, livro_tag.c.tag_id, livro_tag.c.livro_id, q, pagina, por_pagina)

    # ---------- escrita ----------
    def criar(self, dados: DadosLivro, localizacao_id: str | None = None,
              formatos: list[str] | None = None, livro_id: str | None = None) -> Livro:
        with self.bancos.sessao_catalogo() as s:
            livro = Livro(id=livro_id or novo_id(), titulo=dados.titulo or "?",
                          localizacao_id=localizacao_id,
                          formatos=",".join(sorted(set(formatos or []))))
            s.add(livro)
            s.flush()
            self._aplicar(s, livro, dados)
            s.commit()
            return self._carregar(s, livro.id)

    def atualizar(self, livro_id: str, dados: DadosLivro) -> Livro:
        with self.bancos.sessao_catalogo() as s:
            livro = self._obter(s, livro_id, incluir_excluidos=True)
            self._aplicar(s, livro, dados)
            livro.atualizado_em = agora()
            s.commit()
            return self._carregar(s, livro.id)

    def definir_localizacao(self, livro_id: str, localizacao_id: str | None,
                            formatos: list[str]) -> None:
        with self.bancos.sessao_catalogo() as s:
            livro = self._obter(s, livro_id, incluir_excluidos=True)
            livro.localizacao_id = localizacao_id
            livro.formatos = ",".join(sorted(set(formatos)))
            livro.atualizado_em = agora()
            s.commit()

    def definir_capa(self, livro_id: str, tem_capa: bool) -> None:
        with self.bancos.sessao_catalogo() as s:
            livro = self._obter(s, livro_id, incluir_excluidos=True)
            livro.tem_capa = tem_capa
            s.commit()

    def mover_para_lixeira(self, livro_id: str) -> Livro:
        with self.bancos.sessao_catalogo() as s:
            livro = self._obter(s, livro_id)
            livro.excluido = True
            livro.excluido_em = agora()
            s.commit()
            return livro

    def restaurar(self, livro_id: str) -> Livro:
        with self.bancos.sessao_catalogo() as s:
            livro = self._obter(s, livro_id, incluir_excluidos=True)
            livro.excluido = False
            livro.excluido_em = None
            s.commit()
            return livro

    def apagar_definitivo(self, livro_id: str) -> None:
        """Uso interno: desfazer uma importaÃ§Ã£o que falhou. NÃ£o exposto na interface."""
        with self.bancos.sessao_catalogo() as s:
            livro = s.get(Livro, livro_id)
            if livro:
                s.delete(livro)
                s.commit()

    # ---------- leitura ----------
    def _obter(self, s: Session, livro_id: str, incluir_excluidos: bool = False) -> Livro:
        livro = s.get(Livro, livro_id)
        if not livro or (livro.excluido and not incluir_excluidos):
            raise LivroNaoEncontrado(livro_id)
        return livro

    def _carregar(self, s: Session, livro_id: str) -> Livro:
        return s.get(Livro, livro_id)

    def obter(self, livro_id: str, incluir_excluidos: bool = False) -> Livro:
        with self.bancos.sessao_catalogo() as s:
            return self._obter(s, livro_id, incluir_excluidos)

    def por_localizacao(self, localizacao_id: str) -> Livro | None:
        with self.bancos.sessao_catalogo() as s:
            return s.scalar(select(Livro).where(Livro.localizacao_id == localizacao_id))

    def por_isbn(self, isbn: str) -> Livro | None:
        isbn = limpar_isbn(isbn)
        if not isbn:
            return None
        with self.bancos.sessao_catalogo() as s:
            return s.scalar(select(Livro).where(Livro.isbn == isbn, Livro.excluido.is_(False)))

    def listar(self, f: FiltrosLivros, pagina: int | None = 1,
               por_pagina: int | None = None) -> Pagina[Livro]:
        pagina, por_pagina = normalizar_paginacao(pagina, por_pagina)
        consulta = select(Livro).where(Livro.excluido.is_(f.excluidos))

        if f.q:
            for termo in normalizar(f.q).split():
                consulta = consulta.where(Livro.busca.contains(termo, autoescape=True))
        if f.autor:
            consulta = consulta.where(Livro.autores.any(Autor.nome_busca.contains(normalizar(f.autor), autoescape=True)))
        if f.categoria:
            consulta = consulta.where(Livro.categorias.any(Categoria.nome_busca == normalizar(f.categoria)))
        if f.tag:
            consulta = consulta.where(Livro.tags.any(Tag.nome_busca == normalizar(f.tag)))
        if f.idioma:
            consulta = consulta.where(Livro.idioma == f.idioma.strip().lower())
        if f.formato:
            consulta = consulta.where(Livro.formatos.contains(f.formato.strip().lower(), autoescape=True))
        if f.ano_min is not None:
            consulta = consulta.where(Livro.ano >= f.ano_min)
        if f.ano_max is not None:
            consulta = consulta.where(Livro.ano <= f.ano_max)
        if f.sem_arquivo:
            consulta = consulta.where(or_(Livro.localizacao_id.is_(None), Livro.formatos == ""))

        coluna = ORDENS.get(f.ordem, Livro.criado_em)
        ordem = coluna.asc() if f.direcao == "asc" else coluna.desc()
        # nulos sempre por Ãºltimo; desempate estÃ¡vel por tÃ­tulo e id
        consulta = consulta.order_by(coluna.is_(None), ordem, Livro.ordem_titulo, Livro.id)

        with self.bancos.sessao_catalogo() as s:
            total = s.scalar(select(func.count()).select_from(consulta.order_by(None).subquery()))
            itens = list(s.scalars(consulta.offset((pagina - 1) * por_pagina).limit(por_pagina)))
        return Pagina(itens=itens, pagina=pagina, por_pagina=por_pagina, total=total or 0)

    def listar_autores(self, q: str | None = None, pagina: int | None = 1,
                       por_pagina: int | None = None) -> Pagina[tuple[Autor, int]]:
        return self._listar_termos(Autor, livro_autor.c.autor_id, livro_autor.c.livro_id, q, pagina, por_pagina)

    def listar_categorias(self, q: str | None = None, pagina: int | None = 1,
                          por_pagina: int | None = None) -> Pagina[tuple[Categoria, int]]:
        return self._listar_termos(Categoria, livro_categoria.c.categoria_id,
                                   livro_categoria.c.livro_id, q, pagina, por_pagina)

    def _listar_termos(self, modelo, col_fk, col_livro, q, pagina, por_pagina):
        pagina, por_pagina = normalizar_paginacao(pagina, por_pagina)
        contagem = (select(col_fk.label("tid"), func.count().label("n"))
                    .join(Livro, Livro.id == col_livro)
                    .where(Livro.excluido.is_(False))
                    .group_by(col_fk).subquery())
        consulta = (select(modelo, contagem.c.n)
                    .join(contagem, contagem.c.tid == modelo.id))
        if q:
            consulta = consulta.where(modelo.nome_busca.contains(normalizar(q), autoescape=True))
        consulta = consulta.order_by(modelo.nome_busca)
        with self.bancos.sessao_catalogo() as s:
            total = s.scalar(select(func.count()).select_from(consulta.order_by(None).subquery()))
            itens = [tuple(r) for r in s.execute(
                consulta.offset((pagina - 1) * por_pagina).limit(por_pagina))]
        return Pagina(itens=itens, pagina=pagina, por_pagina=por_pagina, total=total or 0)

    def idiomas(self) -> list[str]:
        with self.bancos.sessao_catalogo() as s:
            return [i for i in s.scalars(
                select(Livro.idioma).where(Livro.idioma.is_not(None), Livro.excluido.is_(False))
                .distinct().order_by(Livro.idioma))]

    def todas_localizacoes(self) -> dict[str, tuple[str, bool]]:
        """localizacao_id -> (livro_id, excluido). Usado pelo verificador."""
        with self.bancos.sessao_catalogo() as s:
            return {loc: (lid, exc) for lid, loc, exc in s.execute(
                select(Livro.id, Livro.localizacao_id, Livro.excluido)
                .where(Livro.localizacao_id.is_not(None)))}

    def livros_sem_localizacao(self) -> list[Livro]:
        with self.bancos.sessao_catalogo() as s:
            return list(s.scalars(select(Livro).where(
                Livro.localizacao_id.is_(None), Livro.excluido.is_(False))))
