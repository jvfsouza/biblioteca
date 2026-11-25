import pytest

from app.storage import StorageLocal
from app.util import detectar_formato, limpar_isbn, nome_arquivo_seguro, normalizar
from tests.conftest import fazer_epub, fazer_invalido, fazer_mobi, fazer_pdf


@pytest.mark.parametrize("entrada,esperado", [
    ("Memórias Póstumas", "memorias postumas"),
    ("  AÇÃO   e  Reação ", "acao e reacao"),
    ("", ""),
    (None, ""),
])
def test_normalizar(entrada, esperado):
    assert normalizar(entrada) == esperado


@pytest.mark.parametrize("entrada,esperado", [
    ("978-85-359-1484-9", "9788535914849"),
    ("0-306-40615-x", "030640615X"),
    ("123", None),
    ("", None),
    (None, None),
])
def test_limpar_isbn(entrada, esperado):
    assert limpar_isbn(entrada) == esperado


def test_detectar_formato(arquivos_dir):
    assert detectar_formato(fazer_pdf(arquivos_dir / "a.pdf"), "a.pdf") == "pdf"
    assert detectar_formato(fazer_epub(arquivos_dir / "a.epub"), "a.epub") == "epub"
    m = fazer_mobi(arquivos_dir / "a.mobi")
    assert detectar_formato(m, "a.mobi") == "mobi"
    assert detectar_formato(m, "a.azw3") == "azw3"


def test_detectar_formato_rejeita_extensao_falsa(arquivos_dir):
    assert detectar_formato(fazer_invalido(arquivos_dir / "falso.pdf"), "falso.pdf") is None
    # PDF verdadeiro com extensão errada continua sendo PDF (conteúdo manda)
    assert detectar_formato(fazer_pdf(arquivos_dir / "x.txt"), "x.txt") == "pdf"


def test_nome_arquivo_seguro():
    assert nome_arquivo_seguro('a<b>c:d"e/f\\g|h?i*j') == "abcdefghij"
    assert nome_arquivo_seguro("  nome   com  espaços . ") == "nome com espaços"
    assert nome_arquivo_seguro("...") == "livro"
    assert len(nome_arquivo_seguro("x" * 500)) == 120


@pytest.mark.parametrize("key", ["../x", "../../etc/passwd", "ab/../../x"])
def test_storage_path_traversal(tmp_path, key):
    s = StorageLocal(tmp_path / "livros")
    with pytest.raises(ValueError):
        s.caminho_local(key)
    with pytest.raises(ValueError):
        s.existe(key)


def test_storage_salvar_listar_remover(tmp_path):
    s = StorageLocal(tmp_path / "livros")
    origem = tmp_path / "o.bin"
    origem.write_bytes(b"abc")
    s.salvar(origem, "ab/c/d.pdf")
    assert s.existe("ab/c/d.pdf")
    assert s.listar_keys() == ["ab/c/d.pdf"]
    s.remover("ab/c/d.pdf")
    assert not s.existe("ab/c/d.pdf")
