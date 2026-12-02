"""Leitor de PDF no navegador (docs/specs/leitor-pdf.md)."""
from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

from app.contexto import Contexto
from app.servicos.metadados import MetadadosService
from tests.conftest import _cliente, fazer_config, fazer_epub, fazer_pdf, logar


def _pdf(c, arquivos_dir, titulo="Vidas Secas"):
    p = fazer_pdf(arquivos_dir / "l.pdf", titulo=titulo, autor="Graciliano Ramos")
    return p, c.biblioteca.importar(p, "l.pdf")


def test_conteudo_exige_sessao(cliente_anonimo, c, arquivos_dir):
    _, r = _pdf(c, arquivos_dir)
    resp = cliente_anonimo.get(f"/arquivos/{r.arquivo.id}/conteudo")
    assert resp.status_code == 303 and resp.headers["location"].startswith("/login")
    assert cliente_anonimo.get(f"/arquivos/{r.arquivo.id}/ler").status_code == 303


def test_conteudo_pdf_inline(cliente, c, arquivos_dir):
    p, r = _pdf(c, arquivos_dir)
    resp = cliente.get(f"/arquivos/{r.arquivo.id}/conteudo")
    assert resp.status_code == 200
    assert resp.content == p.read_bytes()
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["content-disposition"].startswith("inline")
    assert resp.headers["cache-control"] == "private, max-age=3600"
    assert resp.headers["accept-ranges"] == "bytes"


def test_conteudo_range_206(cliente, c, arquivos_dir):
    p, r = _pdf(c, arquivos_dir)
    total = len(p.read_bytes())
    resp = cliente.get(f"/arquivos/{r.arquivo.id}/conteudo", headers={"Range": "bytes=0-99"})
    assert resp.status_code == 206
    assert resp.content == p.read_bytes()[:100]
    assert resp.headers["content-range"] == f"bytes 0-99/{total}"
    assert resp.headers["accept-ranges"] == "bytes"


def test_inexistente_404(cliente):
    assert cliente.get("/arquivos/nao-existe/conteudo").status_code == 404
    assert cliente.get("/arquivos/nao-existe/ler").status_code == 404


def test_conteudo_arquivo_sumiu_410(cliente, c, arquivos_dir):
    _, r = _pdf(c, arquivos_dir)
    c.arquivos.caminho(r.arquivo).unlink()
    assert cliente.get(f"/arquivos/{r.arquivo.id}/conteudo").status_code == 410


def test_ler_redireciona_para_viewer(cliente, c, arquivos_dir):
    _, r = _pdf(c, arquivos_dir)
    resp = cliente.get(f"/arquivos/{r.arquivo.id}/ler")
    assert resp.status_code == 302
    destino = urlsplit(resp.headers["location"])
    assert destino.path == "/static/pdfjs/web/viewer.html"
    q = parse_qs(destino.query)
    assert q["arquivo"] == [r.arquivo.id]
    assert q["file"] == [f"/arquivos/{r.arquivo.id}/conteudo"]
    assert q["titulo"] == ["Vidas Secas"]
    # o viewer vendorizado existe e é servido
    assert cliente.get(destino.path).status_code == 200
    assert cliente.get("/static/pdfjs-config.js").status_code == 200


def test_rate_limit_isenta_conteudo_mas_nao_download(tmp_path):
    c = Contexto.criar(fazer_config(tmp_path, limite_geral_min=60, limite_download_min=15),
                       MetadadosService(online=False))
    pdf = fazer_pdf(tmp_path / "f" / "a.pdf")
    arq = c.biblioteca.importar(pdf, "a.pdf").arquivo
    with _cliente(c) as cl:
        logar(cl)
        codigos = {cl.get(f"/arquivos/{arq.id}/conteudo", headers={"Range": "bytes=0-9"}).status_code
                   for _ in range(100)}
        assert codigos == {206}
        assert {cl.get("/static/pdfjs/web/viewer.html").status_code for _ in range(70)} == {200}
        down = [cl.get(f"/arquivos/{arq.id}/download").status_code for _ in range(6)]
        assert down[:5] == [200] * 5 and down[5] == 429
    c.bancos.fechar()


def test_livro_html_mostra_ler_para_pdf(cliente, c, arquivos_dir):
    _, r = _pdf(c, arquivos_dir)
    html = cliente.get(f"/livros/{r.livro.id}").text
    assert f'href="/arquivos/{r.arquivo.id}/ler"' in html and 'target="_blank"' in html


def test_api_ler_url(cliente, c, arquivos_dir):
    _, r = _pdf(c, arquivos_dir)
    j = cliente.get(f"/api/livros/{r.livro.id}").json()
    arqs = j["arquivos"]
    assert arqs[0]["ler_url"] == f"/arquivos/{r.arquivo.id}/ler"


def test_isencao_rate_limit_nao_contornavel(tmp_path):
    c = Contexto.criar(fazer_config(tmp_path, limite_geral_min=60, limite_download_min=15),
                       MetadadosService(online=False))
    pdf = fazer_pdf(tmp_path / "f" / "a.pdf")
    arq = c.biblioteca.importar(pdf, "a.pdf").arquivo
    with _cliente(c) as cl:
        logar(cl)
        cods = [cl.get(f"/arquivos/{arq.id}/download/x/conteudo").status_code for _ in range(70)]
        assert 429 in cods
    c.bancos.fechar()
