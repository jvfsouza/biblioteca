"""Aplicação FastAPI: autenticação, rotas comuns, API e interface web."""
from __future__ import annotations

import logging
import re
from contextlib import asynccontextmanager
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import (FileResponse, JSONResponse, PlainTextResponse,
                               RedirectResponse, Response)
from fastapi.staticfiles import StaticFiles

from app.api import router as api_router
from app.auth import COOKIE_SESSAO, ip_cliente, verificar_senha
from app.config import Config, carregar_config
from app.contexto import Contexto
from app.servicos.arquivos import ArquivoNaoEncontrado
from app.servicos.catalogo import LivroNaoEncontrado
from app.templating import PASTA, templates
from app.util import nome_arquivo_seguro
from app.web import router as web_router

log = logging.getLogger("biblioteca")

TIPOS_MIDIA = {"pdf": "application/pdf", "epub": "application/epub+zip",
               "mobi": "application/x-mobipocket-ebook", "azw3": "application/vnd.amazon.ebook"}


def _destino_seguro(proximo: str | None) -> str:
    """Só aceita caminhos relativos do próprio site (evita open redirect)."""
    if not proximo or not proximo.startswith("/") or "\\" in proximo:
        return "/"
    partes = urlsplit(proximo)
    if partes.scheme or partes.netloc or proximo.startswith("//"):
        return "/"
    return proximo


# Rotas do leitor isentas do rate limit (um segmento de id, casamento exato).
_ROTA_CONTEUDO = re.compile(r"/arquivos/[^/]+/(?:conteudo|progresso)")
FORMATOS_LEITURA = ("pdf", "epub")
MAX_POSICAO = 500


def _verificar_taxa(c: Contexto, request: Request, ip: str) -> tuple[bool, int]:
    """Rate limit em camadas: geral para tudo (menos /static) e mais restrito
    para downloads e uploads. Retorna (limitado, segundos para tentar de novo)."""
    caminho = request.url.path
    if caminho.startswith("/static/") or caminho == "/saude":
        return False, 0
    # O leitor faz muitas requisições Range e salva o progresso com frequência: fora do limitador
    # (continua exigindo sessão no middleware).
    # Casamento exato (um segmento de id): "/arquivos/x/download/../conteudo" etc. não escapam.
    if _ROTA_CONTEUDO.fullmatch(caminho):
        return False, 0
    limitadores = [c.taxa_geral]
    if caminho.endswith("/download"):
        limitadores.append(c.taxa_download)
    elif request.method == "POST" and request.headers.get("content-type", "").startswith("multipart/"):
        limitadores.append(c.taxa_upload)
    for lim in limitadores:
        ok, espera = lim.permitir(ip)
        if not ok:
            return True, espera
    return False, 0


def criar_app(config: Config | None = None, contexto: Contexto | None = None) -> FastAPI:
    config = config or (contexto.config if contexto else carregar_config())
    if not config.senha_hash or not config.chave_secreta:
        raise RuntimeError("Senha ou chave secreta não configuradas. "
                           "Rode: python -m app.cli configurar")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        c: Contexto = app.state.ctx
        if c.config.observar_entrada:
            c.entrada.iniciar()
        yield
        c.entrada.parar()
        c.bancos.fechar()

    app = FastAPI(title="Biblioteca", lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.state.ctx = contexto or Contexto.criar(config)

    # ---------- middleware de autenticação e cabeçalhos ----------
    @app.middleware("http")
    async def autenticacao(request: Request, call_next):
        c: Contexto = request.app.state.ctx
        caminho = request.url.path
        publica = caminho in ("/login", "/robots.txt", "/favicon.ico", "/saude") or caminho.startswith("/static/")

        ip = ip_cliente(request)
        limitado, espera = _verificar_taxa(c, request, ip)

        tamanho = request.headers.get("content-length")
        if limitado:
            log.warning("Rate limit atingido: IP %s em %s %s", ip, request.method, caminho)
            msg = "Muitas requisições. Aguarde um pouco e tente de novo."
            resp = (JSONResponse({"detail": msg}, 429) if caminho.startswith("/api/")
                    else PlainTextResponse(msg, 429))
            resp.headers["Retry-After"] = str(espera)
        elif tamanho and tamanho.isdigit() and int(tamanho) > c.config.max_upload_bytes + 1024 * 1024:
            resp = JSONResponse({"detail": f"Arquivo maior que {c.config.max_upload_mb} MB."}, 413)
        elif publica or c.sessao.validar(request.cookies.get(COOKIE_SESSAO)):
            resp = await call_next(request)
        elif caminho.startswith("/api/") or request.headers.get("hx-request"):
            resp = JSONResponse({"detail": "Não autenticado."}, 401)
            if request.headers.get("hx-request"):
                resp.headers["HX-Redirect"] = "/login"
        else:
            alvo = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            resp = RedirectResponse(f"/login?proximo={quote(alvo)}", 303)

        resp.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        return resp

    # ---------- rotas públicas ----------
    @app.get("/robots.txt", response_class=PlainTextResponse)
    def robots():
        return "User-agent: *\nDisallow: /\n"

    @app.get("/saude")
    def saude():
        return {"ok": True}

    @app.get("/login")
    def pagina_login(request: Request, proximo: str = "/"):
        return templates.TemplateResponse(request, "login.html",
                                          {"proximo": _destino_seguro(proximo), "erro": None})

    @app.post("/login")
    def fazer_login(request: Request, usuario: str = Form(""), senha: str = Form(""),
                    proximo: str = Form("/")):
        c: Contexto = request.app.state.ctx
        ip = ip_cliente(request)
        destino = _destino_seguro(proximo)
        if c.limitador.bloqueado(ip):
            return templates.TemplateResponse(
                request, "login.html",
                {"proximo": destino, "erro": "Muitas tentativas. Tente de novo em 15 minutos."},
                status_code=429)
        if usuario == c.config.usuario and verificar_senha(senha, c.config.senha_hash):
            c.limitador.limpar(ip)
            resp = RedirectResponse(destino, 303)
            resp.set_cookie(COOKIE_SESSAO, c.sessao.criar(usuario), max_age=c.sessao.max_idade,
                            httponly=True, secure=c.config.cookie_seguro, samesite="lax")
            return resp
        c.limitador.registrar_falha(ip)
        log.warning("Login falhou para o IP %s", ip)
        return templates.TemplateResponse(
            request, "login.html", {"proximo": destino, "erro": "Usuário ou senha incorretos."},
            status_code=401)

    @app.post("/logout")
    def logout():
        resp = RedirectResponse("/login", 303)
        resp.delete_cookie(COOKIE_SESSAO)
        return resp

    # ---------- rotas autenticadas comuns ----------
    @app.get("/arquivos/{arquivo_id}/download")
    def download(request: Request, arquivo_id: str):
        c: Contexto = request.app.state.ctx
        try:
            arq, livro, caminho = c.biblioteca.arquivo_para_download(arquivo_id)
        except ArquivoNaoEncontrado as e:
            raise HTTPException(404, "Arquivo não encontrado.") from e
        if not caminho.is_file():
            raise HTTPException(410, "O arquivo sumiu do armazenamento. Rode a verificação.")
        autor = livro.autores[0].nome if livro and livro.autores else None
        base = f"{livro.titulo} - {autor}" if autor else (livro.titulo if livro else arq.id)
        return FileResponse(caminho, media_type=TIPOS_MIDIA.get(arq.formato, "application/octet-stream"),
                            filename=f"{nome_arquivo_seguro(base)}.{arq.formato}")

    def _arquivo_leitura(c: Contexto, arquivo_id: str):
        """Arquivo legível no navegador. `arquivo_para_download` já dá 404 para arquivo
        excluído ou livro na lixeira; aqui também para formatos sem leitor (MOBI/AZW3)."""
        try:
            arq, livro, caminho = c.biblioteca.arquivo_para_download(arquivo_id)
        except ArquivoNaoEncontrado as e:
            raise HTTPException(404, "Arquivo não encontrado.") from e
        if arq.formato not in FORMATOS_LEITURA:
            raise HTTPException(404, "Leitura disponível só para PDF e EPUB.")
        return arq, livro, caminho

    @app.get("/arquivos/{arquivo_id}/conteudo")
    def conteudo(request: Request, arquivo_id: str):
        """PDF/EPUB inline para o leitor (suporta Range → 206)."""
        arq, _livro, caminho = _arquivo_leitura(request.app.state.ctx, arquivo_id)
        if not caminho.is_file():
            raise HTTPException(410, "O arquivo sumiu do armazenamento. Rode a verificação.")
        return FileResponse(caminho, media_type=TIPOS_MIDIA[arq.formato],
                            headers={"Content-Disposition": "inline",
                                     "Cache-Control": "private, max-age=3600"})

    @app.get("/arquivos/{arquivo_id}/ler")
    def ler(request: Request, arquivo_id: str):
        arq, livro, _caminho = _arquivo_leitura(request.app.state.ctx, arquivo_id)
        titulo = livro.titulo if livro else arq.id
        if arq.formato == "epub":
            return templates.TemplateResponse(request, "leitor_epub.html",
                                              {"arquivo": arq, "titulo": titulo})
        return RedirectResponse(
            f"/static/pdfjs/web/viewer.html?file={quote(f'/arquivos/{arq.id}/conteudo', safe='')}"
            f"&titulo={quote(titulo, safe='')}&arquivo={quote(arq.id, safe='')}", 302)

    # ---------- progresso de leitura (servidor é a fonte da verdade) ----------
    def _progresso_json(c: Contexto, arquivo_id: str) -> dict:
        p = c.arquivos.obter_progresso(arquivo_id)
        return {"posicao": p.posicao if p else None,
                "atualizado_em": p.atualizado_em.isoformat() if p else None}

    @app.get("/arquivos/{arquivo_id}/progresso")
    def obter_progresso(request: Request, arquivo_id: str):
        c: Contexto = request.app.state.ctx
        _arquivo_leitura(c, arquivo_id)
        return JSONResponse(_progresso_json(c, arquivo_id), headers={"Cache-Control": "no-store"})

    @app.api_route("/arquivos/{arquivo_id}/progresso", methods=["PUT", "POST"])
    async def salvar_progresso(request: Request, arquivo_id: str):
        # Sem token CSRF no projeto: o cookie é SameSite=Lax e aqui exigimos JSON
        # (um formulário de outro site não consegue enviar application/json sem preflight CORS).
        c: Contexto = request.app.state.ctx
        if not request.headers.get("content-type", "").split(";")[0].strip() == "application/json":
            return JSONResponse({"detail": "Envie application/json."}, 415)
        try:
            corpo = await request.json()
        except ValueError:
            return JSONResponse({"detail": "JSON inválido."}, 400)
        posicao = corpo.get("posicao") if isinstance(corpo, dict) else None
        if not isinstance(posicao, str) or not posicao.strip() or len(posicao) > MAX_POSICAO:
            return JSONResponse({"detail": f"'posicao' deve ser texto de 1 a {MAX_POSICAO} caracteres."}, 422)
        _arquivo_leitura(c, arquivo_id)
        c.arquivos.salvar_progresso(arquivo_id, posicao.strip())
        return JSONResponse(_progresso_json(c, arquivo_id))

    @app.get("/livros/{livro_id}/capa")
    def capa(request: Request, livro_id: str):
        c: Contexto = request.app.state.ctx
        try:
            c.catalogo.obter(livro_id, incluir_excluidos=True)
        except LivroNaoEncontrado as e:
            raise HTTPException(404) from e
        caminho = c.biblioteca.caminho_capa(livro_id)
        if not caminho.is_file():
            raise HTTPException(404)
        cab = caminho.read_bytes()[:12]
        tipo = ("image/png" if cab.startswith(b"\x89PNG") else
                "image/gif" if cab.startswith(b"GIF8") else
                "image/webp" if cab[8:12] == b"WEBP" else "image/jpeg")
        return FileResponse(caminho, media_type=tipo,
                            headers={"Cache-Control": "private, max-age=86400"})

    @app.get("/favicon.ico")
    def favicon():
        return Response(status_code=204)

    app.include_router(api_router)
    app.include_router(web_router)
    app.mount("/static", StaticFiles(directory=str(PASTA / "static")), name="static")
    return app


def app_padrao() -> FastAPI:
    """Usado pelo uvicorn: `uvicorn app.main:app_padrao --factory`."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return criar_app()
