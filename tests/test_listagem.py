import pytest

from app.servicos.catalogo import FiltrosLivros
from tests.conftest import dados


@pytest.fixture
def acervo(c):
    """30 livros variados criados direto no catálogo."""
    livros = []
    for i in range(30):
        livros.append(c.catalogo.criar(
            dados(f"Livro {i:02d}", autores=[f"Autor {i % 3}"],
                  categorias=["Ficção" if i % 2 else "História"],
                  idioma="pt" if i % 3 else "en",
                  ano=None if i % 5 == 0 else 1950 + i),
            localizacao_id=f"loc-{i}", formatos=["pdf"] if i % 2 else ["epub", "mobi"]))
    livros.append(c.catalogo.criar(dados("Memórias Póstumas de Brás Cubas",
                                         autores=["Machado de Assis"], ano=1881, idioma="pt",
                                         categorias=["Romance"])))
    return livros


def _titulos(p):
    return [l.titulo for l in p.itens]


def test_total_e_paginas(c, acervo):
    p = c.catalogo.listar(FiltrosLivros(), 1, 10)
    assert p.total == 31 and p.total_paginas == 4 and len(p.itens) == 10
    assert p.tem_proxima and not p.tem_anterior
    p4 = c.catalogo.listar(FiltrosLivros(), 4, 10)
    assert len(p4.itens) == 1 and not p4.tem_proxima
    assert c.catalogo.listar(FiltrosLivros(), 99, 10).itens == []
    # sem repetição entre páginas
    todos = [l.id for n in range(1, 5) for l in c.catalogo.listar(FiltrosLivros(), n, 10).itens]
    assert len(set(todos)) == 31


def test_por_pagina_limitado_no_servico(c, acervo):
    assert c.catalogo.listar(FiltrosLivros(), 1, 1000).por_pagina == 100
    assert c.catalogo.listar(FiltrosLivros(), 0, 0).pagina == 1


def test_ordem_titulo(c, acervo):
    asc = _titulos(c.catalogo.listar(FiltrosLivros(ordem="titulo", direcao="asc"), 1, 100))
    assert asc == sorted(asc, key=lambda t: t.lower())
    desc = _titulos(c.catalogo.listar(FiltrosLivros(ordem="titulo", direcao="desc"), 1, 100))
    assert desc == list(reversed(asc))


def test_ordem_autor(c, acervo):
    itens = c.catalogo.listar(FiltrosLivros(ordem="autor", direcao="asc"), 1, 100).itens
    nomes = [l.autores[0].nome for l in itens]
    assert nomes == sorted(nomes, key=str.lower)


@pytest.mark.parametrize("direcao", ["asc", "desc"])
def test_ordem_ano_nulos_por_ultimo(c, acervo, direcao):
    anos = [l.ano for l in c.catalogo.listar(FiltrosLivros(ordem="ano", direcao=direcao), 1, 100).itens]
    nao_nulos = [a for a in anos if a is not None]
    assert anos[len(nao_nulos):] == [None] * 6
    assert nao_nulos == sorted(nao_nulos, reverse=direcao == "desc")


def test_filtros(c, acervo):
    L = lambda **kw: c.catalogo.listar(FiltrosLivros(**kw), 1, 100)  # noqa: E731
    assert _titulos(L(q="MEMORIAS postumas")) == ["Memórias Póstumas de Brás Cubas"]
    assert _titulos(L(q="bras machado")) == ["Memórias Póstumas de Brás Cubas"]
    assert L(q="bras inexistente").total == 0
    assert L(autor="autor 1").total == 10
    assert L(autor="ASSIS").total == 1
    assert L(categoria="ficcao").total == 15
    assert L(idioma="EN").total == 10
    assert L(formato="pdf").total == 15
    assert L(formato="mobi").total == 15
    assert L(ano_min=1970).total == len([i for i in range(30) if i % 5 and 1950 + i >= 1970])
    assert L(ano_min=1960, ano_max=1965).total == 4  # 1961..1964 (1960 e 1965 são nulos)
    assert _titulos(L(sem_arquivo=True)) == ["Memórias Póstumas de Brás Cubas"]
    assert L(q="livro", formato="pdf", idioma="pt").total == len(
        [i for i in range(30) if i % 2 and i % 3])


def test_busca_curinga_like(c):
    c.catalogo.criar(dados("Desconto 100% garantido"))
    c.catalogo.criar(dados("1000 anos de solidão"))
    assert c.catalogo.listar(FiltrosLivros(q="100%"), 1, 100).total == 1


def test_autores_categorias_ignoram_excluidos(c, cliente):
    a = c.catalogo.criar(dados("A", autores=["Zé"], categorias=["Poesia"]))
    c.catalogo.criar(dados("B", autores=["Zé"], categorias=["Poesia"]))
    c.biblioteca.excluir_livro(a.id)
    au = cliente.get("/api/autores").json()
    assert [(i["nome"], i["livros"]) for i in au["itens"]] == [("Zé", 1)]
    ca = cliente.get("/api/categorias?q=poe").json()
    assert [(i["nome"], i["livros"]) for i in ca["itens"]] == [("Poesia", 1)]


# ---------------- HTTP ----------------
def test_api_paginacao(cliente, acervo):
    j = cliente.get("/api/livros?por_pagina=7&pagina=5").json()
    assert j["total"] == 31 and j["total_paginas"] == 5 and len(j["itens"]) == 3
    assert cliente.get("/api/livros?pagina=50").json()["itens"] == []
    assert cliente.get("/api/livros?por_pagina=101").status_code == 422
    assert cliente.get("/api/livros?por_pagina=0").status_code == 422
    assert cliente.get("/api/livros?pagina=0").status_code == 422
    assert cliente.get("/api/livros?por_pagina=100").json()["por_pagina"] == 100


def test_api_filtros(cliente, acervo):
    g = lambda qs: cliente.get("/api/livros?por_pagina=100&" + qs).json()  # noqa: E731
    assert g("q=memorias")["total"] == 1
    assert g("autor=Autor%202")["total"] == 10
    assert g("categoria=Hist%C3%B3ria")["total"] == 15
    assert g("idioma=en")["total"] == 10
    assert g("formato=epub")["total"] == 15
    assert g("ano_min=1975&ano_max=1979")["total"] == 4
    assert g("sem_arquivo=true")["total"] == 1
    t = [i["titulo"] for i in g("ordem=titulo&direcao=asc")["itens"]]
    assert t[0] == "Livro 00" and t[-1].startswith("Memórias")
