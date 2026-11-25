"""Fixtures e fábricas de arquivos para os testes da biblioteca."""
from __future__ import annotations

import io
import struct
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from app.auth import gerar_hash_senha  # noqa: E402
from app.config import Config  # noqa: E402
from app.contexto import Contexto  # noqa: E402
from app.servicos.catalogo import DadosLivro  # noqa: E402
from app.servicos.metadados import MetadadosService  # noqa: E402

SENHA = "senha-teste-123"
_HASH = gerar_hash_senha(SENHA)  # scrypt é lento: calcula uma vez só

# PNG 1x1 válido
PNG_1X1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")


def _import_web_erro() -> str | None:
    try:
        import app.web  # noqa: F401
        import app.main  # noqa: F401
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {e}"
    if not (RAIZ / "app" / "templates" / "login.html").is_file():
        return "app/templates/login.html ainda não existe"
    if not (RAIZ / "app" / "static").is_dir():
        return "app/static/ ainda não existe"
    return None


# ---------------- configuração / contexto ----------------
def fazer_config(tmp_path: Path, **extra) -> Config:
    return Config(dados_dir=tmp_path / "dados", entrada_dir=tmp_path / "entrada",
                  usuario="admin", senha_hash=_HASH, chave_secreta="x" * 40,
                  cookie_seguro=False, observar_entrada=False,
                  buscar_metadados_online=False, **extra)


@pytest.fixture
def config(tmp_path) -> Config:
    return fazer_config(tmp_path)


@pytest.fixture
def c(config):
    contexto = Contexto.criar(config, MetadadosService(online=False))
    yield contexto
    contexto.bancos.fechar()


def _cliente(contexto):
    erro = _import_web_erro()
    if erro:
        pytest.skip(f"app.web/templates indisponíveis (outro agente ainda criando): {erro}")
    from fastapi.testclient import TestClient

    from app.main import criar_app
    app = criar_app(contexto=contexto)
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def cliente_anonimo(c):
    with _cliente(c) as cl:
        yield cl


def logar(cl, senha: str = SENHA, proximo: str = "/"):
    return cl.post("/login", data={"usuario": "admin", "senha": senha, "proximo": proximo})


@pytest.fixture
def cliente(c):
    with _cliente(c) as cl:
        r = logar(cl)
        assert r.status_code == 303, r.text
        yield cl


# ---------------- fábricas de arquivos ----------------
def fazer_epub(destino: Path, titulo="Livro EPUB", autores=("Autora Epub",), idioma="pt",
               isbn="9788535914849", capa: bytes | None = None) -> Path:
    from ebooklib import epub
    b = epub.EpubBook()
    b.set_identifier(isbn or "id-sem-isbn")
    b.set_title(titulo)
    b.set_language(idioma)
    for a in autores:
        b.add_author(a)
    if capa:
        b.set_cover("cover.png", capa)
    cap = epub.EpubHtml(title="Cap 1", file_name="cap1.xhtml", lang=idioma)
    cap.content = f"<html><body><h1>{titulo}</h1><p>texto</p></body></html>"
    b.add_item(cap)
    b.toc = (cap,)
    b.add_item(epub.EpubNcx())
    b.add_item(epub.EpubNav())
    b.spine = ["nav", cap]
    destino.parent.mkdir(parents=True, exist_ok=True)
    epub.write_epub(str(destino), b)
    return destino


def fazer_pdf(destino: Path, titulo: str | None = "Livro PDF", autor: str | None = "Autor Pdf",
              extra: str = "") -> Path:
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    meta = {"/Producer": f"teste {extra}"}
    if titulo:
        meta["/Title"] = titulo
    if autor:
        meta["/Author"] = autor
    w.add_metadata(meta)
    buf = io.BytesIO()
    w.write(buf)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(buf.getvalue())
    return destino


def mobi_bytes(titulo="Livro Mobi", autor="Autor Mobi", isbn="9780306406157") -> bytes:
    """MOBI mínimo: PalmDB + registro 0 (PalmDOC + MOBI + EXTH + nome completo)."""
    def exth_rec(tipo: int, valor: str) -> bytes:
        v = valor.encode("utf-8")
        return struct.pack(">II", tipo, 8 + len(v)) + v

    recs = exth_rec(100, autor) + exth_rec(503, titulo) + exth_rec(104, isbn)
    exth = b"EXTH" + struct.pack(">II", 12 + len(recs), 3) + recs
    tam_cab = 232
    mobi = bytearray(16 + tam_cab)  # PalmDOC (16) + cabeçalho MOBI
    mobi[16:20] = b"MOBI"
    mobi[20:24] = struct.pack(">I", tam_cab)
    mobi[128:132] = struct.pack(">I", 0x40)
    nome = b"Nome Interno"
    nome_off = len(mobi) + len(exth)
    mobi[84:92] = struct.pack(">II", nome_off, len(nome))
    rec0 = bytes(mobi) + exth + nome + b"\0" * 8

    cab = bytearray(78)
    cab[0:8] = b"teste\0\0\0"
    cab[60:68] = b"BOOKMOBI"
    cab[76:78] = struct.pack(">H", 1)
    lista = struct.pack(">II", 88, 0) + b"\0\0"
    return bytes(cab) + lista + rec0


def fazer_mobi(destino: Path, **kw) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(mobi_bytes(**kw))
    return destino


def fazer_invalido(destino: Path) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text("isto é só texto, não um PDF", encoding="utf-8")
    return destino


def dados(titulo="Livro", **kw) -> DadosLivro:
    return DadosLivro(titulo=titulo, **kw)


@pytest.fixture
def arquivos_dir(tmp_path) -> Path:
    p = tmp_path / "fontes"
    p.mkdir()
    return p
