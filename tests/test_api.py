import os
from urllib.parse import unquote

from app.servicos.metadados import Metadados
from tests.conftest import PNG_1X1, fazer_config, fazer_epub, fazer_invalido, fazer_pdf


def test_crud_livro(cliente):
    r = cliente.post("/api/livros", json={"titulo": "Grande Sertão", "autores": ["Guimarães Rosa"],
                                          "isbn": "978-85-359-1484-9", "ano": 1956})
    assert r.status_code == 201
    j = r.json()
    assert j["autores"] == ["Guimarães Rosa"] and j["isbn"] == "9788535914849"
    assert j["formatos"] == [] and j["arquivos"] == []
    lid = j["id"]

    r = cliente.patch(f"/api/livros/{lid}", json={"titulo": "Grande Sertão: Veredas",
                                                    "autores": ["João Guimarães Rosa", "Outro"]})
    assert r.status_code == 200
    assert r.json()["autores"] == ["João Guimarães Rosa", "Outro"]
    assert r.json()["isbn"] is None  # PATCH substitui todos os campos
    assert cliente.get("/api/livros?q=veredas joao").json()["total"] == 1
    assert cliente.get("/api/livros?autor=Guimaraes").json()["total"] == 1
    assert cliente.get("/api/autores?q=outro").json()["total"] == 1

    assert cliente.patch("/api/livros/nao-existe", json={"titulo": "x"}).status_code == 404
    assert cliente.patch(f"/api/livros/{lid}", json={"titulo": ""}).status_code == 422
    assert cliente.patch(f"/api/livros/{lid}", json={"titulo": "   "}).status_code == 422
    assert cliente.post("/api/livros", json={"titulo": "x", "ano": 3000}).status_code == 422
    assert cliente.get("/api/livros/nao-existe").status_code == 404


def test_criar_por_isbn(cliente, c, monkeypatch):
    chamadas = []

    def por_isbn(isbn):
        chamadas.append(isbn)
        if "0000" in isbn:
            return None
        return Metadados(titulo="Livro do ISBN", autores=["Fulano"], isbn="9780306406157",
                         fonte="Mock")
    monkeypatch.setattr(c.metadados, "por_isbn", por_isbn)
    r = cliente.post("/api/livros/isbn", json={"isbn": "978-0-306-40615-7"})
    assert r.status_code == 201
    assert r.json()["titulo"] == "Livro do ISBN" and r.json()["isbn"] == "9780306406157"
    lid = r.json()["id"]
    r = cliente.post("/api/livros/isbn", json={"isbn": "9780306406157"})
    assert r.status_code == 409
    assert cliente.post("/api/livros/isbn", json={"isbn": "9780000000000"}).status_code == 404
    j = cliente.get("/api/metadados/isbn/9780306406157").json()
    assert j["titulo"] == "Livro do ISBN" and j["livro_existente_id"] == lid
    assert "capa_bytes" not in j


def test_metadados_offline_nao_acessa_rede(c, monkeypatch):
    import httpx

    def proibido(*a, **k):
        raise AssertionError("rede acessada")
    monkeypatch.setattr(httpx, "get", proibido)
    assert c.metadados.por_isbn("9780306406157") is None
    assert c.metadados.baixar_capa("https://x/y.jpg") is None


def test_metadados_online_mockado(monkeypatch):
    import httpx

    from app.servicos.metadados import MetadadosService

    class Resp:
        def __init__(self, status, dados):
            self.status_code, self._d, self.headers = status, dados, {}

        def json(self):
            return self._d

        def raise_for_status(self):
            pass

    def falso(url, params=None, **k):
        if "api/books" in url:
            return Resp(200, {"ISBN:9780306406157": {
                "title": "OL Título", "authors": [{"name": "OL Autor"}],
                "publish_date": "March 2001", "publishers": [{"name": "Ed"}]}})
        return Resp(200, {"languages": [{"key": "/languages/por"}], "description": "Sinopse"})
    monkeypatch.setattr(httpx, "get", falso)
    m = MetadadosService(online=True).por_isbn("978-0-306-40615-7")
    assert (m.titulo, m.autores, m.ano, m.editora, m.idioma, m.sinopse, m.fonte) == (
        "OL Título", ["OL Autor"], 2001, "Ed", "pt", "Sinopse", "Open Library")


def test_importar_upload(cliente, c, arquivos_dir):
    p = fazer_epub(arquivos_dir / "u.epub", titulo="Upado", capa=PNG_1X1)
    with open(p, "rb") as f:
        r = cliente.post("/api/importar", files={"arquivo": ("u.epub", f, "application/epub+zip")})
    assert r.status_code == 201, r.text
    j = r.json()
    assert j["titulo"] == "Upado" and j["formatos"] == ["epub"]
    assert j["fonte_metadados"] == "EPUB"
    assert j["capa_url"] == f"/livros/{j['id']}/capa"
    rc = cliente.get(j["capa_url"])
    assert rc.status_code == 200 and rc.content == PNG_1X1
    assert rc.headers["content-type"] == "image/png"
    assert cliente.get("/livros/nao-existe/capa").status_code == 404

    with open(p, "rb") as f:
        assert cliente.post("/api/importar", files={"arquivo": ("u.epub", f)}).status_code == 409
    falso = fazer_invalido(arquivos_dir / "f.pdf")
    with open(falso, "rb") as f:
        assert cliente.post("/api/importar", files={"arquivo": ("f.pdf", f)}).status_code == 415
    assert cliente.post("/api/importar", files={"arquivo": ("v.pdf", b"")}).status_code == 400
    assert os.listdir(c.config.tmp_dir) == []  # temporários apagados


def test_enviar_formato_para_livro(cliente, c, arquivos_dir):
    lid = cliente.post("/api/livros", json={"titulo": "Manual"}).json()["id"]
    p = fazer_pdf(arquivos_dir / "m.pdf")
    with open(p, "rb") as f:
        r = cliente.post(f"/api/livros/{lid}/arquivos", files={"arquivo": ("m.pdf", f)})
    assert r.status_code == 201
    assert r.json()["formatos"] == ["pdf"] and r.json()["titulo"] == "Manual"
    with open(p, "rb") as f:
        assert cliente.post("/api/livros/x/arquivos", files={"arquivo": ("m.pdf", f)}).status_code == 404


def test_download(cliente, c, arquivos_dir):
    p = fazer_pdf(arquivos_dir / "d.pdf", titulo="Vidas Secas", autor="Graciliano Ramos")
    r = c.biblioteca.importar(p, "d.pdf")
    resp = cliente.get(f"/arquivos/{r.arquivo.id}/download")
    assert resp.status_code == 200
    assert resp.content == p.read_bytes()
    assert resp.headers["content-type"] == "application/pdf"
    cd = resp.headers["content-disposition"]
    assert cd.startswith("attachment;")
    assert "Vidas Secas - Graciliano Ramos.pdf" in unquote(cd)
    assert cliente.get("/arquivos/nao-existe/download").status_code == 404
    # arquivo sumiu do disco -> 410
    c.arquivos.caminho(r.arquivo).unlink()
    assert cliente.get(f"/arquivos/{r.arquivo.id}/download").status_code == 410


def test_upload_maior_que_limite(tmp_path, arquivos_dir):
    from fastapi.testclient import TestClient

    from app.contexto import Contexto
    from app.servicos.metadados import MetadadosService
    from tests.conftest import _cliente, logar

    ctx = Contexto.criar(fazer_config(tmp_path, max_upload_mb=1), MetadadosService(online=False))
    try:
        with _cliente(ctx) as cl:
            assert isinstance(cl, TestClient)
            logar(cl)
            grande = b"%PDF-1.4\n" + b"0" * (1024 * 1024 + 10)  # passa no middleware, falha no stream
            r = cl.post("/api/importar", files={"arquivo": ("g.pdf", grande)})
            assert r.status_code == 413
            enorme = b"%PDF-1.4\n" + b"0" * (3 * 1024 * 1024)  # barrado pelo content-length
            r = cl.post("/api/importar", files={"arquivo": ("g.pdf", enorme)})
            assert r.status_code == 413
            assert os.listdir(ctx.config.tmp_dir) == []
            assert ctx.arquivos.todos() == []
    finally:
        ctx.bancos.fechar()


def test_verificacao_e_varrer_api(cliente, c, arquivos_dir):
    assert cliente.get("/api/verificacao").json()["ok"] is True
    fazer_pdf(c.config.entrada_dir / "Autor X - Livro Y.pdf", titulo=None, autor=None)
    res = cliente.post("/api/entrada/varrer").json()["resultados"]
    assert len(res) == 1 and res[0]["ok"] and res[0]["titulo"] == "Livro Y"
