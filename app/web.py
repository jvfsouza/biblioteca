"""Interface web (HTML gerado no servidor + HTMX opcional)."""
from __future__ import annotations

import re
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse

from app.contexto import Contexto, ctx
from app.servicos.arquivos import ArquivoNaoEncontrado
from app.servicos.biblioteca import (ArquivoDuplicado, ErroImportacao, FormatoNaoSuportado,
                                     metadados_para_dados)
from app.servicos.catalogo import DadosLivro, FiltrosLivros, LivroNaoEncontrado
from app.templating import templates
from app.upload import upload_temporario
from app.util import limpar_isbn

router = APIRouter()

FORMATOS = ("pdf", "epub", "mobi", "azw3")
ORDENS = {"titulo": "Título", "autor": "Autor", "ano": "Ano", "criado_em": "Data de cadastro"}
POR_PAGINA_OPCOES = (30, 60, 90)
POR_PAGINA_PADRAO = 60
MAX_CAPA = 10 * 1024 * 1024


# ---------- auxiliares ----------
def _render(request: Request, nome: str, contexto: dict | None = None, status: int = 200):
    return templates.TemplateResponse(request, nome, contexto or {}, status_code=status)


def _redir(url: str) -> RedirectResponse:
    return RedirectResponse(url, 303)


def _int(v: str | None) -> int | None:
    try:
        return int(str(v).strip()) if v not in (None, "") else None
    except ValueError:
        return None


def _pagina(v: str | None) -> int:
    return max(1, _int(v) or 1)


def _lista(texto: str | None) -> list[str]:
    return [p.strip() for p in re.split(r"[,;]", texto or "") if p.strip()]


def _nao_encontrado(request: Request, msg: str = "Livro não encontrado."):
    return _render(request, "404.html", {"mensagem": msg}, 404)


def _form_livro(livro=None, dados: DadosLivro | None = None) -> dict:
    """Valores (strings) para preencher o formulário de livro."""
    if dados is not None:
        return {"titulo": dados.titulo or "", "subtitulo": dados.subtitulo or "",
                "autores": ", ".join(dados.autores), "categorias": ", ".join(dados.categorias),
                "tags": ", ".join(dados.tags or []),
                "isbn": dados.isbn or "", "ano": dados.ano or "", "editora": dados.editora or "",
                "idioma": dados.idioma or "", "sinopse": dados.sinopse or "",
                "capa_url": dados.capa_url or ""}
    if livro is not None:
        return {"titulo": livro.titulo, "subtitulo": livro.subtitulo or "",
                "autores": ", ".join(a.nome for a in livro.autores),
                "categorias": ", ".join(c.nome for c in livro.categorias),
                "tags": ", ".join(t.nome for t in livro.tags),
                "isbn": livro.isbn or "", "ano": livro.ano or "", "editora": livro.editora or "",
                "idioma": livro.idioma or "", "sinopse": livro.sinopse or "",
                "capa_url": livro.capa_url or ""}
    return {k: "" for k in ("titulo", "subtitulo", "autores", "categorias", "tags", "isbn", "ano",
                            "editora", "idioma", "sinopse", "capa_url")}


async def _ler_form_livro(request: Request) -> tuple[dict, DadosLivro | None, dict]:
    """Lê e valida os campos do formulário de livro. Retorna (valores, dados, erros)."""
    form = await request.form()
    v = {k: str(form.get(k) or "").strip() for k in _form_livro()}
    erros: dict[str, str] = {}
    if not v["titulo"]:
        erros["titulo"] = "O título é obrigatório."
    ano = None
    if v["ano"]:
        ano = _int(v["ano"])
        if ano is None or not (0 < ano <= 2100):
            erros["ano"] = "Informe um ano válido (ex.: 1998)."
    if v["isbn"] and not limpar_isbn(v["isbn"]):
        erros["isbn"] = "ISBN inválido (use 10 ou 13 dígitos)."
    if v["capa_url"] and not v["capa_url"].lower().startswith(("http://", "https://")):
        erros["capa_url"] = "A URL da capa deve começar com http:// ou https://."
    if erros:
        return v, None, erros
    dados = DadosLivro(titulo=v["titulo"], subtitulo=v["subtitulo"] or None,
                       autores=_lista(v["autores"]), categorias=_lista(v["categorias"]),
                       isbn=v["isbn"] or None, ano=ano, editora=v["editora"] or None,
                       idioma=v["idioma"] or None, sinopse=v["sinopse"] or None,
                       capa_url=v["capa_url"] or None, tags=_lista(v["tags"]))
    return v, dados, erros


def _erro_upload(e: Exception, c: Contexto) -> tuple[str, object]:
    """Mensagem amigável para erros de importação/upload. Retorna (mensagem, livro_existente)."""
    if isinstance(e, ArquivoDuplicado):
        return str(e), e.livro
    if isinstance(e, HTTPException):
        if e.status_code == 413:
            return (f"Arquivo maior que {c.config.max_upload_mb} MB. Pelo site (Cloudflare) o "
                    "limite é de 100 MB por envio. Para arquivos grandes, copie-os para a pasta "
                    f"de entrada no PC: {c.config.entrada_dir}"), None
        return str(e.detail), None
    return str(e), None


def _ctx_adicionar(c: Contexto, **extra) -> dict:
    base = {"entrada_dir": str(c.config.entrada_dir), "max_mb": c.config.max_upload_mb,
            "formatos": FORMATOS, "erro": None, "duplicado": None, "resultados": None,
            "valores": _form_livro(), "erros": {}}
    base.update(extra)
    return base


# ---------- lista de livros ----------
@router.get("/")
def inicio(request: Request, c: Contexto = Depends(ctx), q: str = "", autor: str = "",
           categoria: str = "", tag: str = "", idioma: str = "", formato: str = "", ano_min: str = "",
           ano_max: str = "", sem_arquivo: str = "", ordem: str = "criado_em",
           direcao: str = "desc", por_pagina: str = "", pagina: str = "1", msg: str = ""):
    ordem = ordem if ordem in ORDENS else "criado_em"
    direcao = direcao if direcao in ("asc", "desc") else "desc"
    formato = formato if formato in FORMATOS else ""
    pp = _int(por_pagina)
    pp = pp if pp in POR_PAGINA_OPCOES else POR_PAGINA_PADRAO
    f = FiltrosLivros(q=q.strip() or None, autor=autor.strip() or None,
                      categoria=categoria.strip() or None, tag=tag.strip() or None, idioma=idioma.strip() or None,
                      formato=formato or None, ano_min=_int(ano_min), ano_max=_int(ano_max),
                      sem_arquivo=bool(sem_arquivo), ordem=ordem, direcao=direcao)
    pag = c.catalogo.listar(f, _pagina(pagina), pp)
    params = {"q": q, "autor": autor, "categoria": categoria, "tag": tag, "idioma": idioma,
              "formato": formato, "ano_min": ano_min, "ano_max": ano_max,
              "sem_arquivo": "1" if sem_arquivo else "", "ordem": ordem, "direcao": direcao,
              "por_pagina": pp if pp != POR_PAGINA_PADRAO else ""}
    contexto = {"pag": pag, "params": params, "msg": msg, "ordens": ORDENS,
                "formatos": FORMATOS, "por_pagina_opcoes": POR_PAGINA_OPCOES, "pp": pp,
                "base_url": "/"}
    if request.headers.get("hx-request") and request.headers.get("hx-target") == "resultados":
        return _render(request, "_resultados.html", contexto)
    contexto["categorias"] = [cat for cat, _ in c.catalogo.listar_categorias(None, 1, 100).itens]
    contexto["idiomas"] = c.catalogo.idiomas()
    contexto["tags"] = c.catalogo.todas_tags()
    return _render(request, "index.html", contexto)


# ---------- detalhes ----------
@router.get("/livros/{livro_id}")
def detalhes(request: Request, livro_id: str, c: Contexto = Depends(ctx), msg: str = "",
             erro: str = ""):
    try:
        livro, arquivos = c.biblioteca.detalhes(livro_id)
    except LivroNaoEncontrado:
        return _nao_encontrado(request)
    return _render(request, "livro.html", {"livro": livro, "arquivos": arquivos, "msg": msg,
                                           "erro": erro, "formatos": FORMATOS,
                                           "max_mb": c.config.max_upload_mb,
                                           "todas_tags": c.catalogo.todas_tags()})


@router.post("/livros/{livro_id}/tags")
def adicionar_tags(request: Request, livro_id: str, tags: str = Form(""), c: Contexto = Depends(ctx)):
    try:
        if _lista(tags):
            c.catalogo.adicionar_tags(livro_id, _lista(tags))
    except LivroNaoEncontrado:
        return _nao_encontrado(request)
    return _redir(f"/livros/{livro_id}#tags")


@router.post("/livros/{livro_id}/tags/{tag_id}/remover")
def remover_tag(request: Request, livro_id: str, tag_id: int, c: Contexto = Depends(ctx)):
    try:
        c.catalogo.remover_tag(livro_id, tag_id)
    except LivroNaoEncontrado:
        return _nao_encontrado(request)
    return _redir(f"/livros/{livro_id}#tags")


@router.post("/livros/{livro_id}/arquivos")
def enviar_formato(request: Request, livro_id: str, arquivo: UploadFile = File(None),
                   c: Contexto = Depends(ctx)):
    try:
        c.catalogo.obter(livro_id)
    except LivroNaoEncontrado:
        return _nao_encontrado(request)
    try:
        with upload_temporario(arquivo, c.config) as tmp:
            r = c.biblioteca.importar(tmp, arquivo.filename, livro_id=livro_id)
    except (ErroImportacao, HTTPException) as e:
        mensagem, _ = _erro_upload(e, c)
        return _redir(f"/livros/{livro_id}?erro={quote(mensagem)}")
    return _redir(f"/livros/{livro_id}?msg={quote('Formato ' + r.arquivo.formato.upper() + ' adicionado.')}")


# ---------- edição ----------
@router.get("/livros/{livro_id}/editar")
def editar(request: Request, livro_id: str, c: Contexto = Depends(ctx), novo: str = ""):
    try:
        livro = c.catalogo.obter(livro_id)
    except LivroNaoEncontrado:
        return _nao_encontrado(request)
    return _render(request, "editar.html", {"livro": livro, "valores": _form_livro(livro),
                                            "erros": {}, "novo": bool(novo)})


@router.post("/livros/{livro_id}/editar")
async def salvar_edicao(request: Request, livro_id: str, c: Contexto = Depends(ctx)):
    try:
        livro = c.catalogo.obter(livro_id)
    except LivroNaoEncontrado:
        return _nao_encontrado(request)
    valores, dados, erros = await _ler_form_livro(request)
    form = await request.form()
    capa = form.get("capa")
    conteudo_capa = None
    if capa is not None and getattr(capa, "filename", None):
        conteudo_capa = await capa.read(MAX_CAPA + 1)
        if len(conteudo_capa) > MAX_CAPA:
            erros["capa"] = "A imagem da capa deve ter no máximo 10 MB."
        elif not (capa.content_type or "").startswith("image/"):
            erros["capa"] = "Envie um arquivo de imagem."
        elif not conteudo_capa:
            conteudo_capa = None
    if erros:
        return _render(request, "editar.html", {"livro": livro, "valores": valores,
                                                "erros": erros, "novo": False}, 400)
    try:
        c.biblioteca.atualizar(livro_id, dados)
    except ValueError as e:
        return _render(request, "editar.html", {"livro": livro, "valores": valores,
                                                "erros": {"titulo": str(e)}, "novo": False}, 400)
    if conteudo_capa:
        c.biblioteca.salvar_capa(livro_id, conteudo_capa)
    return _redir(f"/livros/{livro_id}?msg={quote('Alterações salvas.')}")


# ---------- lixeira (mover/restaurar) ----------
@router.post("/livros/{livro_id}/excluir")
def excluir_livro(request: Request, livro_id: str, c: Contexto = Depends(ctx)):
    try:
        livro = c.biblioteca.excluir_livro(livro_id)
    except LivroNaoEncontrado:
        return _nao_encontrado(request)
    return _redir("/?msg=" + quote(f"“{livro.titulo}” foi movido para a lixeira."))


@router.post("/arquivos/{arquivo_id}/excluir")
def excluir_arquivo(request: Request, arquivo_id: str, c: Contexto = Depends(ctx)):
    try:
        arq = c.biblioteca.excluir_arquivo(arquivo_id)
    except ArquivoNaoEncontrado:
        return _nao_encontrado(request, "Arquivo não encontrado.")
    livro = c.catalogo.por_localizacao(arq.localizacao_id)
    destino = f"/livros/{livro.id}" if livro and not livro.excluido else "/lixeira"
    return _redir(destino + "?msg=" + quote(f"Formato {arq.formato.upper()} movido para a lixeira."))


@router.post("/arquivos/{arquivo_id}/restaurar")
def restaurar_arquivo(request: Request, arquivo_id: str, c: Contexto = Depends(ctx)):
    try:
        arq = c.biblioteca.restaurar_arquivo(arquivo_id)
    except ArquivoNaoEncontrado:
        return _nao_encontrado(request, "Arquivo não encontrado.")
    except ErroImportacao as e:
        return _redir("/lixeira?erro=" + quote(str(e)))
    return _redir("/lixeira?msg=" + quote(f"Formato {arq.formato.upper()} restaurado."))


@router.post("/lixeira/{livro_id}/restaurar")
def restaurar_livro(request: Request, livro_id: str, c: Contexto = Depends(ctx)):
    try:
        livro = c.biblioteca.restaurar_livro(livro_id)
    except LivroNaoEncontrado:
        return _nao_encontrado(request)
    return _redir(f"/livros/{livro.id}?msg={quote('Livro restaurado da lixeira.')}")


@router.get("/lixeira")
def lixeira(request: Request, c: Contexto = Depends(ctx), q: str = "", pagina: str = "1",
            msg: str = "", erro: str = ""):
    f = FiltrosLivros(q=q.strip() or None, excluidos=True, ordem="excluido_em", direcao="desc")
    pag = c.catalogo.listar(f, _pagina(pagina), 24)
    return _render(request, "lixeira.html", {
        "pag": pag, "params": {"q": q}, "msg": msg, "erro": erro,
        "avulsos": c.biblioteca.arquivos_excluidos_avulsos(), "base_url": "/lixeira"})


# ---------- adicionar ----------
@router.get("/adicionar")
def adicionar(request: Request, c: Contexto = Depends(ctx)):
    return _render(request, "adicionar.html", _ctx_adicionar(c))


@router.post("/adicionar/arquivo")
def adicionar_arquivo(request: Request, arquivo: UploadFile = File(None), isbn: str = Form(""),
                      c: Contexto = Depends(ctx)):
    try:
        with upload_temporario(arquivo, c.config) as tmp:
            r = c.biblioteca.importar(tmp, arquivo.filename, isbn=isbn.strip() or None)
    except (ErroImportacao, HTTPException) as e:
        mensagem, existente = _erro_upload(e, c)
        status = e.status_code if isinstance(e, HTTPException) else 400
        return _render(request, "adicionar.html",
                       _ctx_adicionar(c, erro=mensagem, duplicado=existente), status)
    return _redir(f"/livros/{r.livro.id}/editar?novo=1")


@router.post("/adicionar/isbn")
def adicionar_isbn(request: Request, isbn: str = Form(""), c: Contexto = Depends(ctx)):
    limpo = limpar_isbn(isbn)
    if not limpo:
        return _render(request, "adicionar.html",
                       _ctx_adicionar(c, erro="ISBN inválido (use 10 ou 13 dígitos)."), 400)
    meta = c.metadados.por_isbn(limpo)
    if meta:
        dados = metadados_para_dados(meta, titulo_padrao="")
        dados.isbn = dados.isbn or limpo
    else:
        dados = DadosLivro(titulo="", isbn=limpo)
    return _render(request, "confirmar_isbn.html", {
        "valores": _form_livro(dados=dados), "erros": {}, "encontrado": meta is not None,
        "existente": c.catalogo.por_isbn(limpo), "isbn": limpo})


@router.post("/adicionar/manual")
async def adicionar_manual(request: Request, c: Contexto = Depends(ctx)):
    valores, dados, erros = await _ler_form_livro(request)
    if erros:
        return _render(request, "adicionar.html", _ctx_adicionar(
            c, valores=valores, erros=erros, erro="Corrija os campos destacados."), 400)
    try:
        livro = c.biblioteca.criar_sem_arquivo(dados)
    except ValueError as e:
        return _render(request, "adicionar.html", _ctx_adicionar(
            c, valores=valores, erro=str(e)), 400)
    return _redir(f"/livros/{livro.id}?msg={quote('Livro cadastrado.')}")


@router.post("/entrada/varrer")
def varrer_entrada(request: Request, c: Contexto = Depends(ctx)):
    resultados = c.entrada.varrer(forcar=True)
    return _render(request, "adicionar.html", _ctx_adicionar(c, resultados=resultados))


# ---------- autores, categorias e tags ----------
@router.get("/tags")
def pagina_tags(request: Request, c: Contexto = Depends(ctx), q: str = "", pagina: str = "1"):
    pag = c.catalogo.listar_tags(q.strip() or None, _pagina(pagina), 96)
    return _render(request, "termos.html", {"pag": pag, "params": {"q": q},
                                            "titulo": "Tags", "campo": "tag",
                                            "base_url": "/tags"})



@router.get("/autores")
def autores(request: Request, c: Contexto = Depends(ctx), q: str = "", pagina: str = "1"):
    pag = c.catalogo.listar_autores(q.strip() or None, _pagina(pagina), 48)
    return _render(request, "termos.html", {"pag": pag, "params": {"q": q}, "titulo": "Autores",
                                            "campo": "autor", "base_url": "/autores"})


@router.get("/categorias")
def categorias(request: Request, c: Contexto = Depends(ctx), q: str = "", pagina: str = "1"):
    pag = c.catalogo.listar_categorias(q.strip() or None, _pagina(pagina), 48)
    return _render(request, "termos.html", {"pag": pag, "params": {"q": q},
                                            "titulo": "Categorias", "campo": "categoria",
                                            "base_url": "/categorias"})


# ---------- verificação ----------
@router.get("/verificacao")
def verificacao(request: Request, c: Contexto = Depends(ctx), hash: str = ""):
    rel = c.verificador.executar(checar_hash=bool(hash))
    return _render(request, "verificacao.html", {"rel": rel, "com_hash": bool(hash)})
