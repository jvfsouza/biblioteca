"""Orquestra operações que envolvem os dois bancos (importação, lixeira, capas).

Não existe transação entre catalogo.db e arquivos.db, então a ordem importa:
- Importar: storage -> arquivos.db -> catalogo.db (catálogo por último: nenhum livro
  aparece sem arquivo). Se um passo falha, os anteriores são desfeitos.
- Excluir livro: catálogo primeiro (some da busca), depois arquivos.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from app.bancos.arquivos import Arquivo
from app.bancos.catalogo import Livro
from app.config import Config
from app.servicos.arquivos import ArquivosService
from app.servicos.catalogo import CatalogoService, DadosLivro
from app.servicos.metadados import Metadados, MetadadosService
from app.util import detectar_formato, limpar_isbn, novo_id, sha256_arquivo

log = logging.getLogger(__name__)


class ErroImportacao(Exception):
    pass


class FormatoNaoSuportado(ErroImportacao):
    pass


class ArquivoDuplicado(ErroImportacao):
    def __init__(self, livro: Livro | None, arquivo: Arquivo):
        self.livro = livro
        self.arquivo = arquivo
        onde = " (está na lixeira)" if (arquivo.excluido or (livro and livro.excluido)) else ""
        titulo = f"“{livro.titulo}”" if livro else "um registro sem livro"
        super().__init__(f"Este arquivo já está cadastrado em {titulo}{onde}.")


@dataclass
class ResultadoImportacao:
    livro: Livro
    arquivo: Arquivo
    novo_livro: bool
    fonte_metadados: str | None


def metadados_para_dados(m: Metadados, titulo_padrao: str = "Sem título") -> DadosLivro:
    return DadosLivro(
        titulo=m.titulo or titulo_padrao, subtitulo=m.subtitulo, autores=m.autores,
        categorias=m.categorias, isbn=m.isbn, ano=m.ano, editora=m.editora,
        idioma=m.idioma, sinopse=m.sinopse, capa_url=m.capa_url,
    )


class BibliotecaService:
    def __init__(self, config: Config, catalogo: CatalogoService,
                 arquivos: ArquivosService, metadados: MetadadosService):
        self.config = config
        self.catalogo = catalogo
        self.arquivos = arquivos
        self.metadados = metadados

    # ---------- importação ----------
    def importar(self, caminho: Path, nome_original: str, isbn: str | None = None,
                 livro_id: str | None = None, dados: DadosLivro | None = None) -> ResultadoImportacao:
        """Importa um arquivo. Com `livro_id`, adiciona um formato a um livro existente.
        Com `dados`, usa esses metadados em vez de buscar automaticamente."""
        formato = detectar_formato(caminho, nome_original)
        if formato is None or formato not in self.config.formatos:
            raise FormatoNaoSuportado(
                f"Formato não suportado: {nome_original}. Aceitos: "
                + ", ".join(f.upper() for f in self.config.formatos) + ".")

        sha = sha256_arquivo(caminho)
        existente = self.arquivos.por_sha256(sha)
        if existente:
            raise ArquivoDuplicado(self.catalogo.por_localizacao(existente.localizacao_id), existente)

        livro_existente = self.catalogo.obter(livro_id) if livro_id else None
        meta: Metadados | None = None
        if not livro_existente and dados is None:
            meta = self.metadados.do_arquivo(caminho, formato, nome_original)
            isbn_final = limpar_isbn(isbn) or meta.isbn
            online = self.metadados.por_isbn(isbn_final) if isbn_final else None
            if online:
                meta = online.completar_com(meta)
                meta.fonte = online.fonte
            dados = metadados_para_dados(meta)

        localizacao = livro_existente.localizacao_id if livro_existente else None
        arq = self.arquivos.salvar(caminho, formato, sha, nome_original, localizacao)

        try:
            if livro_existente:
                loc = arq.localizacao_id
                self.catalogo.definir_localizacao(livro_existente.id, loc, self.arquivos.formatos(loc))
                livro = self.catalogo.obter(livro_existente.id)
                novo = False
            else:
                livro = self.catalogo.criar(dados, localizacao_id=arq.localizacao_id,
                                            formatos=[formato], livro_id=novo_id())
                novo = True
        except Exception:
            self.arquivos.desfazer(arq.id)
            raise

        if novo:
            self._capa_automatica(livro, meta)
            livro = self.catalogo.obter(livro.id)
        elif not livro.tem_capa:
            self.gerar_capa_de_arquivos(livro)
            livro = self.catalogo.obter(livro.id)
        return ResultadoImportacao(livro, arq, novo, meta.fonte if meta else None)

    def criar_sem_arquivo(self, dados: DadosLivro, capa_bytes: bytes | None = None) -> Livro:
        livro = self.catalogo.criar(dados)
        meta = Metadados(capa_url=dados.capa_url, capa_bytes=capa_bytes)
        self._capa_automatica(livro, meta)
        return self.catalogo.obter(livro.id)

    def atualizar(self, livro_id: str, dados: DadosLivro) -> Livro:
        livro = self.catalogo.atualizar(livro_id, dados)
        if not livro.tem_capa and livro.capa_url:
            self._capa_automatica(livro, Metadados(capa_url=livro.capa_url))
            livro = self.catalogo.obter(livro_id)
        return livro

    # ---------- capas ----------
    def caminho_capa(self, livro_id: str) -> Path:
        return self.config.capas_dir / f"{livro_id}.img"

    def salvar_capa(self, livro_id: str, conteudo: bytes) -> None:
        destino = self.caminho_capa(livro_id)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(conteudo)
        self.catalogo.definir_capa(livro_id, True)

    def gerar_capa_de_arquivos(self, livro: Livro) -> bool:
        """Tenta extrair uma capa dos arquivos do livro (EPUB primeiro, depois PDF)."""
        ordem = {"epub": 0, "pdf": 1}
        for arq in sorted(self.arquivos.listar(livro.localizacao_id), key=lambda a: ordem.get(a.formato, 9)):
            caminho = self.arquivos.caminho(arq)
            if not caminho.is_file():
                continue
            conteudo = None
            if arq.formato == "pdf":
                conteudo = self.metadados.capa_pdf(caminho)
            elif arq.formato == "epub":
                try:
                    conteudo = self.metadados._epub(caminho).capa_bytes
                except Exception:
                    conteudo = None
            if conteudo:
                self.salvar_capa(livro.id, conteudo)
                return True
        return False

    def _capa_automatica(self, livro: Livro, meta: Metadados | None) -> None:
        try:
            conteudo = meta.capa_bytes if meta else None
            url = (meta.capa_url if meta else None) or livro.capa_url
            if not conteudo and url:
                conteudo = self.metadados.baixar_capa(url)
            if conteudo:
                self.salvar_capa(livro.id, conteudo)
        except Exception as e:  # capa nunca deve quebrar a importação
            log.warning("Falha ao salvar capa de %s: %s", livro.id, e)

    # ---------- consulta ----------
    def detalhes(self, livro_id: str, incluir_excluidos: bool = False) -> tuple[Livro, list[Arquivo]]:
        livro = self.catalogo.obter(livro_id, incluir_excluidos=incluir_excluidos)
        return livro, self.arquivos.listar(livro.localizacao_id)

    def arquivo_para_download(self, arquivo_id: str) -> tuple[Arquivo, Livro | None, Path]:
        arq = self.arquivos.obter(arquivo_id)
        livro = self.catalogo.por_localizacao(arq.localizacao_id)
        if livro is None or livro.excluido:
            from app.servicos.arquivos import ArquivoNaoEncontrado
            raise ArquivoNaoEncontrado(arquivo_id)
        return arq, livro, self.arquivos.caminho(arq)

    # ---------- lixeira ----------
    def excluir_livro(self, livro_id: str) -> Livro:
        livro = self.catalogo.mover_para_lixeira(livro_id)
        self.arquivos.mover_grupo_para_lixeira(livro.localizacao_id)
        return livro

    def restaurar_livro(self, livro_id: str) -> Livro:
        livro = self.catalogo.obter(livro_id, incluir_excluidos=True)
        excluido_em = livro.excluido_em
        livro = self.catalogo.restaurar(livro_id)
        # O livro é marcado antes dos arquivos, então os arquivos excluídos junto com ele
        # têm excluido_em >= o do livro. Formatos excluídos antes continuam na lixeira.
        self.arquivos.restaurar_grupo(livro.localizacao_id, desde=excluido_em)
        self._sincronizar_formatos(livro)
        return self.catalogo.obter(livro_id)

    def excluir_arquivo(self, arquivo_id: str) -> Arquivo:
        arq = self.arquivos.mover_para_lixeira(arquivo_id)
        livro = self.catalogo.por_localizacao(arq.localizacao_id)
        if livro:
            self._sincronizar_formatos(livro)
        return arq

    def restaurar_arquivo(self, arquivo_id: str) -> Arquivo:
        arq = self.arquivos.obter(arquivo_id, incluir_excluidos=True)
        livro = self.catalogo.por_localizacao(arq.localizacao_id)
        if livro and livro.excluido:
            raise ErroImportacao("Restaure o livro antes de restaurar este arquivo.")
        arq = self.arquivos.restaurar(arquivo_id)
        if livro:
            self._sincronizar_formatos(livro)
        return arq

    def arquivos_excluidos_avulsos(self) -> list[tuple[Arquivo, Livro | None]]:
        """Arquivos na lixeira cujo livro NÃO está na lixeira (formato removido sozinho)."""
        saida = []
        for arq in self.arquivos.listar_excluidos():
            livro = self.catalogo.por_localizacao(arq.localizacao_id)
            if livro is None or not livro.excluido:
                saida.append((arq, livro))
        return saida

    def _sincronizar_formatos(self, livro: Livro) -> None:
        if livro.localizacao_id:
            self.catalogo.definir_localizacao(
                livro.id, livro.localizacao_id, self.arquivos.formatos(livro.localizacao_id))
