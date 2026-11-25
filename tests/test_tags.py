"""Tags pessoais: cadastro, filtro, busca, API e páginas."""
from __future__ import annotations

from app.servicos.catalogo import DadosLivro, FiltrosLivros


def _livro(c, titulo="Livro", tags=None):
    return c.biblioteca.criar_sem_arquivo(DadosLivro(titulo=titulo, tags=tags))


def test_criar_com_tags_e_deduplicar(c):
    l = _livro(c, tags=["Lido", "lido", "  Favorito ", ""])
    assert sorted(t.nome for t in l.tags) == ["Favorito", "Lido"]


def test_tags_reaproveitadas_entre_livros_ignorando_acento(c):
    a = _livro(c, "A", ["Ficção"])
    b = _livro(c, "B", ["ficcao"])
    assert a.tags[0].id == b.tags[0].id
    assert [(t.nome, n) for t, n in c.catalogo.listar_tags().itens] == [("Ficção", 2)]


def test_atualizar_sem_tags_preserva_e_com_lista_substitui(c):
    l = _livro(c, tags=["lido"])
    l = c.biblioteca.atualizar(l.id, DadosLivro(titulo="Novo título"))  # tags=None
    assert [t.nome for t in l.tags] == ["lido"]
    l = c.biblioteca.atualizar(l.id, DadosLivro(titulo="Novo título", tags=["quero ler"]))
    assert [t.nome for t in l.tags] == ["quero ler"]
    l = c.biblioteca.atualizar(l.id, DadosLivro(titulo="Novo título", tags=[]))
    assert l.tags == []


def test_adicionar_e_remover_tag(c):
    l = _livro(c)
    l = c.catalogo.adicionar_tags(l.id, ["lido", "favorito", "Lido"])
    assert sorted(t.nome for t in l.tags) == ["favorito", "lido"]
    fav = next(t for t in l.tags if t.nome == "favorito")
    l = c.catalogo.remover_tag(l.id, fav.id)
    assert [t.nome for t in l.tags] == ["lido"]


def test_filtrar_e_buscar_por_tag(c):
    _livro(c, "Um", ["faculdade"])
    _livro(c, "Dois", ["lazer"])
    _livro(c, "Três", ["faculdade", "lazer"])
    assert {l.titulo for l in c.catalogo.listar(FiltrosLivros(tag="Faculdade")).itens} == {"Um", "Três"}
    assert {l.titulo for l in c.catalogo.listar(FiltrosLivros(q="lazer")).itens} == {"Dois", "Três"}


def test_contagem_de_tags_ignora_lixeira(c):
    a = _livro(c, "A", ["x"])
    _livro(c, "B", ["x"])
    c.biblioteca.excluir_livro(a.id)
    assert [(t.nome, n) for t, n in c.catalogo.listar_tags().itens] == [("x", 1)]


def test_api_tags(cliente, c):
    r = cliente.post("/api/livros", json={"titulo": "API", "tags": ["lido"]})
    assert r.status_code == 201 and [t["nome"] for t in r.json()["tags"]] == ["lido"]
    lid = r.json()["id"]
    # PATCH sem "tags" não apaga as tags
    r = cliente.patch(f"/api/livros/{lid}", json={"titulo": "API 2"})
    assert [t["nome"] for t in r.json()["tags"]] == ["lido"]
    r = cliente.post(f"/api/livros/{lid}/tags", json={"tags": ["favorito"]})
    assert sorted(t["nome"] for t in r.json()["tags"]) == ["favorito", "lido"]
    tid = next(t["id"] for t in r.json()["tags"] if t["nome"] == "lido")
    r = cliente.delete(f"/api/livros/{lid}/tags/{tid}")
    assert [t["nome"] for t in r.json()["tags"]] == ["favorito"]
    assert cliente.get("/api/livros", params={"tag": "favorito"}).json()["total"] == 1
    assert cliente.get("/api/tags").json()["itens"][0]["nome"] == "favorito"
    assert cliente.post("/api/livros/nao-existe/tags", json={"tags": ["a"]}).status_code == 404


def test_paginas_web_de_tags(cliente, c):
    l = _livro(c, "Web", ["<b>negrito</b>"])
    r = cliente.get(f"/livros/{l.id}")
    assert r.status_code == 200 and "&lt;b&gt;negrito&lt;/b&gt;" in r.text
    r = cliente.post(f"/livros/{l.id}/tags", data={"tags": "lido, favorito"}, follow_redirects=False)
    assert r.status_code == 303
    livro = c.catalogo.obter(l.id)
    assert sorted(t.nome for t in livro.tags) == ["<b>negrito</b>", "favorito", "lido"]
    lido = next(t for t in livro.tags if t.nome == "lido")
    r = cliente.post(f"/livros/{l.id}/tags/{lido.id}/remover", follow_redirects=False)
    assert r.status_code == 303 and "lido" not in [t.nome for t in c.catalogo.obter(l.id).tags]
    r = cliente.get("/tags")
    assert r.status_code == 200 and "favorito" in r.text
    r = cliente.get("/", params={"tag": "favorito"})
    assert r.status_code == 200 and "Web" in r.text
    # formulário de edição preserva/edita tags
    r = cliente.post(f"/livros/{l.id}/editar", data={"titulo": "Web", "tags": "novo"},
                     follow_redirects=False)
    assert r.status_code == 303
    assert [t.nome for t in c.catalogo.obter(l.id).tags] == ["novo"]
