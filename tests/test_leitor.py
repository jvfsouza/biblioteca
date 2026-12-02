"""Leitor: lixeira, progresso sincronizado e EPUB (docs/specs/leitor-pdf.md)."""
from __future__ import annotations

from app.contexto import Contexto
from app.servicos.metadados import MetadadosService
from tests.conftest import _cliente, fazer_config, fazer_epub, fazer_mobi, fazer_pdf, logar


def _pdf(c, d, titulo="Vidas Secas"):
    return c.biblioteca.importar(fazer_pdf(d / "l.pdf", titulo=titulo), "l.pdf")


def _epub(c, d, titulo="Dom Casmurro"):
    p = fazer_epub(d / "e.epub", titulo=titulo)
    return p, c.biblioteca.importar(p, "e.epub")


# ---------- lixeira ----------
def test_arquivo_excluido_404_mas_ler_some(cliente, c, arquivos_dir):
    r = _pdf(c, arquivos_dir)
    _, re_ = _epub(c, arquivos_dir)
    c.biblioteca.excluir_arquivo(r.arquivo.id)
    for rota in ("conteudo", "ler", "progresso"):
        assert cliente.get(f"/arquivos/{r.arquivo.id}/{rota}").status_code == 404
    html = cliente.get(f"/livros/{r.livro.id}").text
    assert f"/arquivos/{r.arquivo.id}/ler" not in html


def test_livro_na_lixeira_404(cliente, c, arquivos_dir):
    _, r = _epub(c, arquivos_dir)
    c.biblioteca.excluir_livro(r.livro.id)
    for rota in ("conteudo", "ler", "progresso"):
        assert cliente.get(f"/arquivos/{r.arquivo.id}/{rota}").status_code == 404
    assert cliente.put(f"/arquivos/{r.arquivo.id}/progresso",
                       json={"posicao": "3"}).status_code == 404
    # a página do livro excluído não lista o botão "Ler"
    assert f"/arquivos/{r.arquivo.id}/ler" not in cliente.get(f"/livros/{r.livro.id}").text
    assert f"/arquivos/{r.arquivo.id}/ler" not in cliente.get("/lixeira").text


# ---------- progresso ----------
def test_progresso_get_vazio_put_get(cliente, c, arquivos_dir):
    r = _pdf(c, arquivos_dir)
    url = f"/arquivos/{r.arquivo.id}/progresso"
    vazio = cliente.get(url)
    assert vazio.status_code == 200
    assert vazio.json() == {"posicao": None, "atualizado_em": None}
    assert vazio.headers["cache-control"] == "no-store"
    p = cliente.put(url, json={"posicao": "12"})
    assert p.status_code == 200 and p.json()["posicao"] == "12" and p.json()["atualizado_em"]
    assert cliente.get(url).json()["posicao"] == "12"
    assert cliente.post(url, json={"posicao": "13"}).status_code == 200
    assert cliente.get(url).json()["posicao"] == "13"
    # persistido no arquivos.db
    assert c.arquivos.obter_progresso(r.arquivo.id).posicao == "13"


def test_progresso_epub_cfi(cliente, c, arquivos_dir):
    _, r = _epub(c, arquivos_dir)
    cfi = "epubcfi(/6/4[cap1]!/4/2/1:0)"
    url = f"/arquivos/{r.arquivo.id}/progresso"
    assert cliente.put(url, json={"posicao": cfi}).status_code == 200
    assert cliente.get(url).json()["posicao"] == cfi


def test_progresso_validacao(cliente, c, arquivos_dir):
    r = _pdf(c, arquivos_dir)
    url = f"/arquivos/{r.arquivo.id}/progresso"
    assert cliente.put(url, json={"posicao": "x" * 501}).status_code == 422
    assert cliente.put(url, json={"posicao": "x" * 500}).status_code == 200
    assert cliente.put(url, json={"posicao": ""}).status_code == 422
    assert cliente.put(url, json={"posicao": 5}).status_code == 422
    assert cliente.put(url, json={}).status_code == 422
    assert cliente.put(url, json=["a"]).status_code == 422
    assert cliente.put(url, content=b"{nao json", headers={"content-type": "application/json"}).status_code == 400
    # formulário (o que outro site conseguiria enviar sem preflight) é recusado
    assert cliente.post(url, data={"posicao": "1"}).status_code == 415
    assert cliente.put("/arquivos/nao-existe/progresso", json={"posicao": "1"}).status_code == 404
    mobi = c.biblioteca.importar(fazer_mobi(arquivos_dir / "m.mobi", isbn="9780131103627"), "m.mobi")
    assert cliente.put(f"/arquivos/{mobi.arquivo.id}/progresso", json={"posicao": "1"}).status_code == 404


def test_progresso_sem_sessao(cliente_anonimo, c, arquivos_dir):
    r = _pdf(c, arquivos_dir)
    url = f"/arquivos/{r.arquivo.id}/progresso"
    assert cliente_anonimo.get(url).status_code == 303
    assert cliente_anonimo.put(url, json={"posicao": "1"}).status_code == 303
    assert c.arquivos.obter_progresso(r.arquivo.id) is None


def test_progresso_isento_de_rate_limit_sem_brecha(tmp_path):
    c = Contexto.criar(fazer_config(tmp_path, limite_geral_min=60, limite_download_min=15),
                       MetadadosService(online=False))
    arq = c.biblioteca.importar(fazer_pdf(tmp_path / "f" / "a.pdf"), "a.pdf").arquivo
    with _cliente(c) as cl:
        logar(cl)
        url = f"/arquivos/{arq.id}/progresso"
        cods = {cl.put(url, json={"posicao": str(i)}).status_code for i in range(80)}
        assert cods == {200}
        assert {cl.get(url).status_code for _ in range(80)} == {200}
        # caminhos que só "terminam" em /progresso continuam limitados
        cods = [cl.get(f"/arquivos/{arq.id}/download/x/progresso").status_code for _ in range(70)]
        assert 429 in cods
    c.bancos.fechar()


# ---------- EPUB ----------
def test_epub_conteudo_inline(cliente, c, arquivos_dir):
    p, r = _epub(c, arquivos_dir)
    resp = cliente.get(f"/arquivos/{r.arquivo.id}/conteudo")
    assert resp.status_code == 200
    assert resp.content == p.read_bytes()
    assert resp.headers["content-type"] == "application/epub+zip"
    assert resp.headers["content-disposition"].startswith("inline")
    rng = cliente.get(f"/arquivos/{r.arquivo.id}/conteudo", headers={"Range": "bytes=0-9"})
    assert rng.status_code == 206 and rng.content == p.read_bytes()[:10]


def test_epub_ler_renderiza_template(cliente, c, arquivos_dir):
    _, r = _epub(c, arquivos_dir, titulo="Dom <Casmurro>")
    resp = cliente.get(f"/arquivos/{r.arquivo.id}/ler")
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/html")
    html = resp.text
    assert "<title>Dom &lt;Casmurro&gt;</title>" in html
    assert "/static/epubjs/epub.min.js" in html and "/static/epubjs/jszip.min.js" in html
    assert "/static/leitor-progresso.js" in html
    assert f'"{r.arquivo.id}"' in html
    for est in ("/static/epubjs/epub.min.js", "/static/epubjs/jszip.min.js",
                "/static/leitor-progresso.js"):
        assert cliente.get(est).status_code == 200


def test_mobi_404(cliente, c, arquivos_dir):
    r = c.biblioteca.importar(fazer_mobi(arquivos_dir / "m.mobi"), "m.mobi")
    for rota in ("conteudo", "ler", "progresso"):
        assert cliente.get(f"/arquivos/{r.arquivo.id}/{rota}").status_code == 404
    assert f"/arquivos/{r.arquivo.id}/ler" not in cliente.get(f"/livros/{r.livro.id}").text


def test_botao_ler_pdf_e_epub(cliente, c, arquivos_dir):
    r = _pdf(c, arquivos_dir)
    _, re_ = _epub(c, arquivos_dir)
    assert f'href="/arquivos/{r.arquivo.id}/ler"' in cliente.get(f"/livros/{r.livro.id}").text
    assert f'href="/arquivos/{re_.arquivo.id}/ler"' in cliente.get(f"/livros/{re_.livro.id}").text
    j = cliente.get(f"/api/livros/{re_.livro.id}").json()
    assert j["arquivos"][0]["ler_url"] == f"/arquivos/{re_.arquivo.id}/ler"
