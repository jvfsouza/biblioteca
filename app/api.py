"""API JSON (/api/...). A interface web usa os mesmos serviços."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from app.bancos.arquivos import Arquivo
from app.bancos.catalogo import Livro
from app.contexto import Contexto, ctx
from app.servicos.arquivos import ArquivoNaoEncontrado
from app.servicos.biblioteca import ArquivoDuplicado, ErroImportacao, metadados_para_dados
from app.servicos.catalogo import DadosLivro, FiltrosLivros, LivroNaoEncontrado
from app.servicos.paginacao import POR_PAGINA_MAX, Pagina
from app.upload import upload_temporario

router = APIRouter(prefix="/api", tags=["api"])
Ctx = Annotated[Contexto, Depends(ctx)]


# ---------- serialização ----------
def arquivo_json(a: Arquivo) -> dict:
    d = {
        "id": a.id, "formato": a.formato, "tamanho_bytes": a.tamanho_bytes,
        "nome_original": a.nome_original, "criado_em": a.criado_em.isoformat(),
        "excluido": a.excluido, "download_url": f"/arquivos/{a.id}/download",
    }
    if a.formato in ("pdf", "epub") and not a.excluido:
        d["ler_url"] = f"/arquivos/{a.id}/ler"
    return d


def livro_json(l: Livro, arquivos: list[Arquivo] | None = None) -> dict:
    d = {
        "id": l.id, "titulo": l.titulo, "subtitulo": l.subtitulo,
        "autores": [a.nome for a in l.autores], "categorias": [c.nome for c in l.categorias],
        "tags": [{"id": t.id, "nome": t.nome} for t in l.tags],
        "isbn": l.isbn, "ano": l.ano, "editora": l.editora, "idioma": l.idioma,
        "sinopse": l.sinopse, "formatos": l.lista_formatos,
        "capa_url": f"/livros/{l.id}/capa" if l.tem_capa else None,
        "localizacao_id": l.localizacao_id,
        "excluido": l.excluido,
        "excluido_em": l.excluido_em.isoformat() if l.excluido_em else None,
        "criado_em": l.criado_em.isoformat(), "atualizado_em": l.atualizado_em.isoformat(),
    }
    if arquivos is not None:
        d["arquivos"] = [arquivo_json(a) for a in arquivos]
    return d


def pagina_json(p: Pagina, conv) -> dict:
    return {"itens": [conv(i) for i in p.itens], "pagina": p.pagina, "por_pagina": p.por_pagina,
            "total": p.total, "total_paginas": p.total_paginas}


class LivroEntrada(BaseModel):
    titulo: str = Field(min_length=1, max_length=500)
    subtitulo: str | None = None
    autores: list[str] = []
    categorias: list[str] = []
    isbn: str | None = None
    ano: int | None = Field(default=None, ge=0, le=2100)
    editora: str | None = None
    idioma: str | None = None
    sinopse: str | None = None
    capa_url: str | None = None
    tags: list[str] | None = None

    def dados(self) -> DadosLivro:
        return DadosLivro(**self.model_dump())


class LivroPorIsbn(BaseModel):
    isbn: str


def _nao_encontrado(e: Exception):
    raise HTTPException(404, "Não encontrado.") from e


# ---------- livros ----------
@router.get("/livros")
def listar_livros(
    c: Ctx,
    q: str | None = None, autor: str | None = None, categoria: str | None = None,
    tag: str | None = None, idioma: str | None = None, formato: str | None = None,
    ano_min: int | None = None, ano_max: int | None = None, sem_arquivo: bool = False,
    ordem: str = "criado_em", direcao: str = "desc",
    pagina: int = Query(1, ge=1), por_pagina: int = Query(24, ge=1, le=POR_PAGINA_MAX),
):
    f = FiltrosLivros(q=q, autor=autor, categoria=categoria, tag=tag, idioma=idioma, formato=formato,
                      ano_min=ano_min, ano_max=ano_max, sem_arquivo=sem_arquivo,
                      ordem=ordem, direcao=direcao)
    return pagina_json(c.catalogo.listar(f, pagina, por_pagina), livro_json)


@router.get("/livros/{livro_id}")
def obter_livro(c: Ctx, livro_id: str):
    try:
        livro, arquivos = c.biblioteca.detalhes(livro_id)
    except LivroNaoEncontrado as e:
        _nao_encontrado(e)
    return livro_json(livro, arquivos)


@router.post("/livros", status_code=201)
def criar_livro(c: Ctx, entrada: LivroEntrada):
    try:
        return livro_json(c.biblioteca.criar_sem_arquivo(entrada.dados()), [])
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/livros/isbn", status_code=201)
def criar_por_isbn(c: Ctx, entrada: LivroPorIsbn):
    existente = c.catalogo.por_isbn(entrada.isbn)
    if existente:
        raise HTTPException(409, f"Já existe um livro com este ISBN: {existente.titulo}")
    meta = c.metadados.por_isbn(entrada.isbn)
    if not meta:
        raise HTTPException(404, "Nenhum dado encontrado para este ISBN.")
    return livro_json(c.biblioteca.criar_sem_arquivo(metadados_para_dados(meta)), [])


@router.patch("/livros/{livro_id}")
def atualizar_livro(c: Ctx, livro_id: str, entrada: LivroEntrada):
    try:
        livro = c.biblioteca.atualizar(livro_id, entrada.dados())
    except LivroNaoEncontrado as e:
        _nao_encontrado(e)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return livro_json(livro, c.arquivos.listar(livro.localizacao_id))


@router.delete("/livros/{livro_id}")
def excluir_livro(c: Ctx, livro_id: str):
    try:
        return livro_json(c.biblioteca.excluir_livro(livro_id))
    except LivroNaoEncontrado as e:
        _nao_encontrado(e)


@router.post("/livros/{livro_id}/arquivos", status_code=201)
def enviar_arquivo(c: Ctx, livro_id: str, arquivo: UploadFile = File(...)):
    try:
        c.catalogo.obter(livro_id)
    except LivroNaoEncontrado as e:
        _nao_encontrado(e)
    with upload_temporario(arquivo, c.config) as tmp:
        try:
            r = c.biblioteca.importar(tmp, arquivo.filename, livro_id=livro_id)
        except ArquivoDuplicado as e:
            raise HTTPException(409, str(e)) from e
        except ErroImportacao as e:
            raise HTTPException(415, str(e)) from e
    return livro_json(r.livro, c.arquivos.listar(r.livro.localizacao_id))


@router.post("/importar", status_code=201)
def importar(c: Ctx, arquivo: UploadFile = File(...), isbn: str | None = Form(None)):
    with upload_temporario(arquivo, c.config) as tmp:
        try:
            r = c.biblioteca.importar(tmp, arquivo.filename, isbn=isbn)
        except ArquivoDuplicado as e:
            raise HTTPException(409, str(e)) from e
        except ErroImportacao as e:
            raise HTTPException(415, str(e)) from e
    d = livro_json(r.livro, c.arquivos.listar(r.livro.localizacao_id))
    d["fonte_metadados"] = r.fonte_metadados
    return d


# ---------- arquivos ----------
@router.delete("/arquivos/{arquivo_id}")
def excluir_arquivo(c: Ctx, arquivo_id: str):
    try:
        return arquivo_json(c.biblioteca.excluir_arquivo(arquivo_id))
    except ArquivoNaoEncontrado as e:
        _nao_encontrado(e)


@router.post("/arquivos/{arquivo_id}/restaurar")
def restaurar_arquivo(c: Ctx, arquivo_id: str):
    try:
        return arquivo_json(c.biblioteca.restaurar_arquivo(arquivo_id))
    except ArquivoNaoEncontrado as e:
        _nao_encontrado(e)
    except ErroImportacao as e:
        raise HTTPException(409, str(e)) from e


# ---------- lixeira ----------
@router.get("/lixeira")
def lixeira(c: Ctx, q: str | None = None, pagina: int = Query(1, ge=1),
            por_pagina: int = Query(24, ge=1, le=POR_PAGINA_MAX)):
    f = FiltrosLivros(q=q, excluidos=True, ordem="excluido_em", direcao="desc")
    d = pagina_json(c.catalogo.listar(f, pagina, por_pagina), livro_json)
    d["arquivos_avulsos"] = [
        {**arquivo_json(a), "livro_id": l.id if l else None, "livro_titulo": l.titulo if l else None}
        for a, l in c.biblioteca.arquivos_excluidos_avulsos()]
    return d


@router.post("/lixeira/{livro_id}/restaurar")
def restaurar_livro(c: Ctx, livro_id: str):
    try:
        livro = c.biblioteca.restaurar_livro(livro_id)
    except LivroNaoEncontrado as e:
        _nao_encontrado(e)
    return livro_json(livro, c.arquivos.listar(livro.localizacao_id))


# ---------- auxiliares ----------
@router.get("/metadados/isbn/{isbn}")
def metadados_isbn(c: Ctx, isbn: str):
    meta = c.metadados.por_isbn(isbn)
    if not meta:
        raise HTTPException(404, "Nenhum dado encontrado para este ISBN.")
    d = {k: v for k, v in meta.__dict__.items() if k != "capa_bytes"}
    existente = c.catalogo.por_isbn(isbn)
    d["livro_existente_id"] = existente.id if existente else None
    return d


@router.get("/autores")
def autores(c: Ctx, q: str | None = None, pagina: int = Query(1, ge=1),
            por_pagina: int = Query(50, ge=1, le=POR_PAGINA_MAX)):
    return pagina_json(c.catalogo.listar_autores(q, pagina, por_pagina),
                       lambda t: {"id": t[0].id, "nome": t[0].nome, "livros": t[1]})


@router.get("/categorias")
def categorias(c: Ctx, q: str | None = None, pagina: int = Query(1, ge=1),
               por_pagina: int = Query(50, ge=1, le=POR_PAGINA_MAX)):
    return pagina_json(c.catalogo.listar_categorias(q, pagina, por_pagina),
                       lambda t: {"id": t[0].id, "nome": t[0].nome, "livros": t[1]})


class TagsEntrada(BaseModel):
    tags: list[str] = Field(min_length=1)


@router.post("/livros/{livro_id}/tags")
def adicionar_tags(c: Ctx, livro_id: str, entrada: TagsEntrada):
    try:
        return livro_json(c.catalogo.adicionar_tags(livro_id, entrada.tags))
    except LivroNaoEncontrado as e:
        _nao_encontrado(e)


@router.delete("/livros/{livro_id}/tags/{tag_id}")
def remover_tag(c: Ctx, livro_id: str, tag_id: int):
    try:
        return livro_json(c.catalogo.remover_tag(livro_id, tag_id))
    except LivroNaoEncontrado as e:
        _nao_encontrado(e)


@router.get("/tags")
def tags(c: Ctx, q: str | None = None, pagina: int = Query(1, ge=1),
         por_pagina: int = Query(50, ge=1, le=POR_PAGINA_MAX)):
    return pagina_json(c.catalogo.listar_tags(q, pagina, por_pagina),
                       lambda t: {"id": t[0].id, "nome": t[0].nome, "livros": t[1]})


@router.get("/verificacao")
def verificacao(c: Ctx, checar_hash: bool = False):
    r = c.verificador.executar(checar_hash=checar_hash)
    return {"gerado_em": r.gerado_em, "ok": r.ok, "total_arquivos": r.total_arquivos,
            "total_livros_com_arquivo": r.total_livros_com_arquivo,
            "problemas": [p.__dict__ for p in r.problemas]}


@router.post("/entrada/varrer")
def varrer_entrada(c: Ctx):
    return {"resultados": c.entrada.varrer(forcar=True)}
