import sqlite3

import pytest

from app.servicos.biblioteca import ArquivoDuplicado, FormatoNaoSuportado
from tests.conftest import (PNG_1X1, dados, fazer_epub, fazer_invalido, fazer_mobi, fazer_pdf)


def _linhas(caminho, sql):
    con = sqlite3.connect(caminho)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_importa_epub(c, arquivos_dir):
    p = fazer_epub(arquivos_dir / "x.epub", titulo="Dom Casmurro", autores=("Machado de Assis",),
                   idioma="pt-BR", isbn="978-85-359-1484-9")
    r = c.biblioteca.importar(p, "x.epub")
    assert r.novo_livro
    l = r.livro
    assert l.titulo == "Dom Casmurro"
    assert [a.nome for a in l.autores] == ["Machado de Assis"]
    assert l.isbn == "9788535914849"
    assert l.idioma == "pt"
    assert l.lista_formatos == ["epub"]
    assert r.arquivo.formato == "epub"
    assert c.arquivos.storage.existe(r.arquivo.storage_key)
    assert c.arquivos.caminho(r.arquivo).read_bytes() == p.read_bytes()


def test_importa_pdf(c, arquivos_dir):
    p = fazer_pdf(arquivos_dir / "x.pdf", titulo="O Cortiço", autor="Aluísio Azevedo; Outro")
    l = c.biblioteca.importar(p, "x.pdf").livro
    assert l.titulo == "O Cortiço"
    assert [a.nome for a in l.autores] == ["Aluísio Azevedo", "Outro"]
    assert l.lista_formatos == ["pdf"]


def test_importa_mobi(c, arquivos_dir):
    p = fazer_mobi(arquivos_dir / "x.mobi", titulo="Iracema", autor="José de Alencar",
                   isbn="978-0-306-40615-7")
    l = c.biblioteca.importar(p, "x.mobi").livro
    assert l.titulo == "Iracema"
    assert [a.nome for a in l.autores] == ["José de Alencar"]
    assert l.isbn == "9780306406157"
    assert l.lista_formatos == ["mobi"]


def test_fallback_nome_do_arquivo(c, arquivos_dir):
    p = fazer_pdf(arquivos_dir / "sem_meta.pdf", titulo=None, autor=None)
    l = c.biblioteca.importar(p, "Clarice Lispector - A Hora da Estrela.pdf").livro
    assert l.titulo == "A Hora da Estrela"
    assert [a.nome for a in l.autores] == ["Clarice Lispector"]


def test_formato_nao_suportado(c, arquivos_dir):
    p = fazer_invalido(arquivos_dir / "falso.pdf")
    with pytest.raises(FormatoNaoSuportado):
        c.biblioteca.importar(p, "falso.pdf")
    assert c.arquivos.todos() == []
    assert c.arquivos.storage.listar_keys() == []


def test_duplicado_rejeitado(c, arquivos_dir):
    p = fazer_pdf(arquivos_dir / "a.pdf")
    c.biblioteca.importar(p, "a.pdf")
    with pytest.raises(ArquivoDuplicado):
        c.biblioteca.importar(p, "outro-nome.pdf")
    assert len(c.arquivos.todos()) == 1


def test_duplicado_rejeitado_mesmo_na_lixeira(c, arquivos_dir):
    p = fazer_pdf(arquivos_dir / "a.pdf")
    r = c.biblioteca.importar(p, "a.pdf")
    c.biblioteca.excluir_livro(r.livro.id)
    with pytest.raises(ArquivoDuplicado, match="lixeira"):
        c.biblioteca.importar(p, "a.pdf")


def test_segundo_formato_mesmo_livro(c, arquivos_dir):
    r1 = c.biblioteca.importar(fazer_pdf(arquivos_dir / "a.pdf"), "a.pdf")
    r2 = c.biblioteca.importar(fazer_epub(arquivos_dir / "a.epub"), "a.epub", livro_id=r1.livro.id)
    assert not r2.novo_livro
    assert r2.livro.id == r1.livro.id
    assert r2.livro.lista_formatos == ["epub", "pdf"]
    assert r2.arquivo.localizacao_id == r1.arquivo.localizacao_id
    assert len(c.arquivos.listar(r1.livro.localizacao_id)) == 2


def test_formato_em_livro_sem_arquivo(c, arquivos_dir):
    livro = c.biblioteca.criar_sem_arquivo(dados("Só catálogo"))
    assert livro.localizacao_id is None
    r = c.biblioteca.importar(fazer_pdf(arquivos_dir / "a.pdf"), "a.pdf", livro_id=livro.id)
    assert r.livro.localizacao_id == r.arquivo.localizacao_id
    assert r.livro.lista_formatos == ["pdf"]
    assert r.livro.titulo == "Só catálogo"


def test_capa_do_epub(c, arquivos_dir):
    p = fazer_epub(arquivos_dir / "c.epub", capa=PNG_1X1)
    l = c.biblioteca.importar(p, "c.epub").livro
    assert l.tem_capa
    assert c.biblioteca.caminho_capa(l.id).read_bytes() == PNG_1X1


def test_rollback_se_catalogo_falha(c, arquivos_dir, monkeypatch):
    def falha(*a, **k):
        raise RuntimeError("catálogo caiu")
    monkeypatch.setattr(c.catalogo, "criar", falha)
    with pytest.raises(RuntimeError):
        c.biblioteca.importar(fazer_pdf(arquivos_dir / "a.pdf"), "a.pdf")
    assert c.arquivos.todos() == []
    assert c.arquivos.storage.listar_keys() == []


def test_isbn_online_mockado(c, arquivos_dir, monkeypatch):
    from app.servicos.metadados import Metadados
    vistos = []

    def por_isbn(isbn):
        vistos.append(isbn)
        return Metadados(titulo="Título Online", autores=["Autor Online"], ano=1999,
                         fonte="Mock")
    monkeypatch.setattr(c.metadados, "por_isbn", por_isbn)
    r = c.biblioteca.importar(fazer_pdf(arquivos_dir / "a.pdf"), "a.pdf", isbn="0-306-40615-2")
    assert vistos == ["0306406152"]
    assert r.livro.titulo == "Título Online"
    assert r.livro.ano == 1999
    assert r.fonte_metadados == "Mock"


# ---------------- separação dos dois bancos ----------------
def test_separacao_dos_bancos(c, arquivos_dir):
    r1 = c.biblioteca.importar(fazer_pdf(arquivos_dir / "a.pdf"), "a.pdf")
    c.biblioteca.importar(fazer_epub(arquivos_dir / "a.epub"), "a.epub", livro_id=r1.livro.id)
    cfg = c.config

    tabelas_cat = {t for (t,) in _linhas(cfg.catalogo_db,
                                          "select name from sqlite_master where type='table'")}
    assert "arquivos" not in tabelas_cat
    colunas = set()
    for t in tabelas_cat:
        colunas |= {row[1] for row in _linhas(cfg.catalogo_db, f"pragma table_info({t})")}
    assert not colunas & {"storage_key", "caminho", "sha256", "nome_original"}
    # nenhum valor do catálogo contém a storage_key / pasta de livros
    for t in tabelas_cat:
        for row in _linhas(cfg.catalogo_db, f"select * from {t}"):
            for v in row:
                assert not (isinstance(v, str) and (r1.arquivo.storage_key in v or "livros/" in v))

    tabelas_arq = {t for (t,) in _linhas(cfg.arquivos_db,
                                          "select name from sqlite_master where type='table'")}
    assert tabelas_arq == {"arquivos", "progresso_leitura"}
    locs = _linhas(cfg.arquivos_db, "select distinct localizacao_id from arquivos")
    assert locs == [(r1.livro.localizacao_id,)]
    assert _linhas(cfg.arquivos_db, "select count(*) from arquivos") == [(2,)]
