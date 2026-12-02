from urllib.parse import unquote

import pytest

from app.auth import (COOKIE_SESSAO, GerenciadorSessao, LimitadorLogin, gerar_hash_senha,
                      verificar_senha)
from tests.conftest import SENHA, logar


# ---------------- unidade ----------------
def test_hash_e_verificacao():
    h = gerar_hash_senha("abc")
    assert h.startswith("scrypt$")
    assert verificar_senha("abc", h)
    assert not verificar_senha("abd", h)
    assert gerar_hash_senha("abc") != h  # sal aleatório


@pytest.mark.parametrize("ruim", ["", "lixo", "md5$aa$bb", "scrypt$zz$yy", None])
def test_verificar_hash_invalido(ruim):
    assert verificar_senha("abc", ruim) is False


def test_sessao_valida_e_adulterada():
    g = GerenciadorSessao("k" * 40, 30)
    t = g.criar("admin")
    assert g.validar(t) == "admin"
    assert g.validar(t[:-2] + ("AA" if not t.endswith("AA") else "BB")) is None
    assert g.validar("") is None and g.validar(None) is None
    assert GerenciadorSessao("outra" * 8, 30).validar(t) is None


def test_sessao_expirada(monkeypatch):
    import itsdangerous.timed as timed
    g = GerenciadorSessao("k" * 40, 1)
    t = g.criar("admin")
    real = timed.time.time
    monkeypatch.setattr(timed.time, "time", lambda: real() + 2 * 24 * 3600)
    assert g.validar(t) is None


def test_limitador_bloqueia_apos_5_falhas():
    lim = LimitadorLogin()
    for _ in range(4):
        lim.registrar_falha("1.2.3.4")
    assert not lim.bloqueado("1.2.3.4")
    lim.registrar_falha("1.2.3.4")
    assert lim.bloqueado("1.2.3.4")
    assert not lim.bloqueado("5.6.7.8")
    lim.limpar("1.2.3.4")
    assert not lim.bloqueado("1.2.3.4")


def test_limitador_janela_expira(monkeypatch):
    import app.auth as auth
    lim = LimitadorLogin(max_falhas=2, janela_s=10)
    t = [1000.0]
    monkeypatch.setattr(auth.time, "monotonic", lambda: t[0])
    lim.registrar_falha("ip")
    lim.registrar_falha("ip")
    assert lim.bloqueado("ip")
    t[0] += 11
    assert not lim.bloqueado("ip")


# ---------------- HTTP ----------------
def test_api_sem_login_401(cliente_anonimo):
    r = cliente_anonimo.get("/api/livros")
    assert r.status_code == 401
    assert r.headers["X-Robots-Tag"].startswith("noindex")


def test_pagina_sem_login_redireciona(cliente_anonimo):
    r = cliente_anonimo.get("/")
    assert r.status_code == 303
    assert r.headers["location"].startswith("/login")
    r = cliente_anonimo.get("/livros?q=abc")
    assert unquote(r.headers["location"]) == "/login?proximo=/livros?q=abc"


def test_download_e_capa_exigem_login(cliente_anonimo):
    assert cliente_anonimo.get("/arquivos/x/download").status_code == 303
    assert cliente_anonimo.get("/livros/x/capa").status_code == 303


def test_robots_e_saude_publicos(cliente_anonimo):
    r = cliente_anonimo.get("/robots.txt")
    assert r.status_code == 200
    assert "Disallow: /" in r.text
    assert "noindex" in r.headers["X-Robots-Tag"]
    assert r.headers["X-Frame-Options"] == "DENY"
    assert cliente_anonimo.get("/saude").json() == {"ok": True}


def test_login_ok_define_cookie(cliente_anonimo):
    r = logar(cliente_anonimo, proximo="/livros")
    assert r.status_code == 303
    assert r.headers["location"] == "/livros"
    assert COOKIE_SESSAO in r.cookies
    assert "httponly" in r.headers["set-cookie"].lower()
    assert cliente_anonimo.get("/api/livros").status_code == 200


def test_login_senha_errada(cliente_anonimo):
    r = logar(cliente_anonimo, senha="errada")
    assert r.status_code == 401
    assert COOKIE_SESSAO not in r.cookies
    assert cliente_anonimo.get("/api/livros").status_code == 401


def test_login_rate_limit_429(cliente_anonimo):
    for _ in range(5):
        assert logar(cliente_anonimo, senha="errada").status_code == 401
    r = logar(cliente_anonimo)  # até a senha certa é bloqueada
    assert r.status_code == 429
    assert cliente_anonimo.get("/api/livros").status_code == 401


def test_rate_limit_por_ip_cloudflare(cliente_anonimo):
    for _ in range(5):
        cliente_anonimo.post("/login", data={"usuario": "admin", "senha": "x"},
                             headers={"cf-connecting-ip": "9.9.9.9"})
    r = cliente_anonimo.post("/login", data={"usuario": "admin", "senha": SENHA},
                             headers={"cf-connecting-ip": "9.9.9.9"})
    assert r.status_code == 429
    assert logar(cliente_anonimo).status_code == 303  # outro IP não é afetado


@pytest.mark.parametrize("proximo", ["//evil.com", "https://evil.com", "http://evil.com/x",
                                     "evil.com", ""])
def test_open_redirect_protegido(cliente_anonimo, proximo):
    r = logar(cliente_anonimo, proximo=proximo)
    assert r.status_code == 303
    assert r.headers["location"] == "/"


def test_open_redirect_barra_invertida(cliente_anonimo):
    r = logar(cliente_anonimo, proximo="/\\evil.com")
    assert r.headers["location"] == "/"


def test_logout_limpa_cookie(cliente):
    assert cliente.get("/api/livros").status_code == 200
    r = cliente.post("/logout")
    assert r.status_code == 303
    assert r.headers["location"] == "/login"
    sc = r.headers["set-cookie"].lower()
    assert COOKIE_SESSAO in sc and ("max-age=0" in sc or "expires=" in sc)
    assert cliente.get("/api/livros").status_code == 401


def test_cookie_adulterado_rejeitado(cliente_anonimo):
    cliente_anonimo.cookies.set(COOKIE_SESSAO, "abc.def.ghi")
    assert cliente_anonimo.get("/api/livros").status_code == 401
