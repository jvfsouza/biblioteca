import sqlite3

import pytest

from app.servicos.biblioteca import ErroImportacao
from app.servicos.catalogo import LivroNaoEncontrado
from tests.conftest import dados, fazer_epub, fazer_pdf


def _excluido(db, tabela, campo, valor):
    con = sqlite3.connect(db)
    try:
        return [r[0] for r in con.execute(f"select excluido from {tabela} where {campo}=?", (valor,))]
    finally:
        con.close()


@pytest.fixture
def livro2(c, arquivos_dir):
    r1 = c.biblioteca.importar(fazer_pdf(arquivos_dir / "a.pdf", titulo="Lixo"), "a.pdf")
    r2 = c.biblioteca.importar(fazer_epub(arquivos_dir / "a.epub"), "a.epub", livro_id=r1.livro.id)
    return r1.livro, r1.arquivo, r2.arquivo


def test_soft_delete_servico(c, livro2):
    livro, pdf, epub = livro2
    c.biblioteca.excluir_livro(livro.id)
    assert _excluido(c.config.catalogo_db, "livros", "id", livro.id) == [1]
    assert _excluido(c.config.arquivos_db, "arquivos", "localizacao_id", livro.localizacao_id) == [1, 1]
    assert c.arquivos.caminho(pdf).is_file() and c.arquivos.caminho(epub).is_file()
    with pytest.raises(LivroNaoEncontrado):
        c.catalogo.obter(livro.id)


def test_restaurar_traz_arquivos_menos_formato_excluido_antes(c, livro2):
    livro, pdf, epub = livro2
    c.biblioteca.excluir_arquivo(epub.id)
    assert c.catalogo.obter(livro.id).lista_formatos == ["pdf"]
    c.biblioteca.excluir_livro(livro.id)
    l = c.biblioteca.restaurar_livro(livro.id)
    assert not l.excluido
    assert l.lista_formatos == ["pdf"]
    assert c.arquivos.obter(epub.id, incluir_excluidos=True).excluido
    assert not c.arquivos.obter(pdf.id).excluido


def test_restaurar_formato_de_livro_excluido_falha(c, livro2):
    livro, pdf, _ = livro2
    c.biblioteca.excluir_livro(livro.id)
    with pytest.raises(ErroImportacao):
        c.biblioteca.restaurar_arquivo(pdf.id)


# ---------------- HTTP ----------------
def test_delete_livro_api(cliente, c, livro2):
    livro, pdf, epub = livro2
    assert cliente.get(f"/arquivos/{pdf.id}/download").status_code == 200
    r = cliente.delete(f"/api/livros/{livro.id}")
    assert r.status_code == 200 and r.json()["excluido"] is True
    assert _excluido(c.config.catalogo_db, "livros", "id", livro.id) == [1]
    assert _excluido(c.config.arquivos_db, "arquivos", "localizacao_id", livro.localizacao_id) == [1, 1]
    assert c.arquivos.caminho(pdf).is_file()

    assert cliente.get("/api/livros").json()["total"] == 0
    assert cliente.get(f"/api/livros/{livro.id}").status_code == 404
    assert cliente.get(f"/arquivos/{pdf.id}/download").status_code == 404
    assert cliente.delete(f"/api/livros/{livro.id}").status_code == 404

    lx = cliente.get("/api/lixeira").json()
    assert [i["id"] for i in lx["itens"]] == [livro.id]
    assert lx["arquivos_avulsos"] == []

    r = cliente.post(f"/api/lixeira/{livro.id}/restaurar")
    assert r.status_code == 200
    j = r.json()
    assert j["formatos"] == ["epub", "pdf"] and len(j["arquivos"]) == 2
    assert cliente.get(f"/arquivos/{pdf.id}/download").status_code == 200
    assert cliente.get("/api/lixeira").json()["total"] == 0


def test_delete_formato_api(cliente, c, livro2):
    livro, pdf, epub = livro2
    r = cliente.delete(f"/api/arquivos/{epub.id}")
    assert r.status_code == 200 and r.json()["id"] == epub.id
    j = cliente.get(f"/api/livros/{livro.id}").json()
    assert j["formatos"] == ["pdf"]
    assert [a["id"] for a in j["arquivos"]] == [pdf.id]
    avulsos = cliente.get("/api/lixeira").json()["arquivos_avulsos"]
    assert [(a["id"], a["livro_id"]) for a in avulsos] == [(epub.id, livro.id)]
    assert cliente.get(f"/arquivos/{epub.id}/download").status_code == 404

    # livro excluído depois: restaurar o formato avulso -> 409
    cliente.delete(f"/api/livros/{livro.id}")
    assert cliente.post(f"/api/arquivos/{epub.id}/restaurar").status_code == 409
    # restaurar o livro NÃO traz o epub excluído antes
    j = cliente.post(f"/api/lixeira/{livro.id}/restaurar").json()
    assert j["formatos"] == ["pdf"]
    # agora o formato pode voltar
    assert cliente.post(f"/api/arquivos/{epub.id}/restaurar").status_code == 200
    assert cliente.get(f"/api/livros/{livro.id}").json()["formatos"] == ["epub", "pdf"]


def test_lixeira_404s(cliente):
    assert cliente.post("/api/lixeira/nao-existe/restaurar").status_code == 404
    assert cliente.delete("/api/arquivos/nao-existe").status_code == 404
    assert cliente.post("/api/arquivos/nao-existe/restaurar").status_code == 404


def test_livro_sem_arquivo_na_lixeira(cliente, c):
    l = c.biblioteca.criar_sem_arquivo(dados("Sem arquivo"))
    assert cliente.delete(f"/api/livros/{l.id}").status_code == 200
    assert cliente.post(f"/api/lixeira/{l.id}/restaurar").status_code == 200


def test_json_do_delete_formato_reflete_estado(cliente, livro2):
    _, _, epub = livro2
    assert cliente.delete(f"/api/arquivos/{epub.id}").json()["excluido"] is True
    assert cliente.post(f"/api/arquivos/{epub.id}/restaurar").json()["excluido"] is False
