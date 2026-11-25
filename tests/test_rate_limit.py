"""Rate limit por IP (geral, download e upload)."""
from __future__ import annotations

import time

from app.auth import LimitadorTaxa
from app.contexto import Contexto
from app.servicos.metadados import MetadadosService
from tests.conftest import _cliente, fazer_config, fazer_pdf, logar


def test_token_bucket_rajada_e_recarga(monkeypatch):
    agora = [1000.0]
    monkeypatch.setattr(time, "monotonic", lambda: agora[0])
    lim = LimitadorTaxa(por_minuto=60, rajada=3)  # 1 ficha/s
    assert [lim.permitir("ip")[0] for _ in range(3)] == [True, True, True]
    ok, espera = lim.permitir("ip")
    assert not ok and espera >= 1
    assert lim.permitir("outro-ip")[0]  # IPs independentes
    agora[0] += 1.0
    assert lim.permitir("ip")[0]


def test_limite_zero_desativa():
    lim = LimitadorTaxa(por_minuto=0)
    assert all(lim.permitir("ip")[0] for _ in range(1000))


def test_limpeza_remove_ips_inativos(monkeypatch):
    agora = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: agora[0])
    lim = LimitadorTaxa(por_minuto=60, rajada=5)
    lim.permitir("a")
    agora[0] = 1000.0
    lim.permitir("b")  # dispara a limpeza (> 300 s)
    assert "a" not in lim._baldes and "b" in lim._baldes


def _contexto(tmp_path, **cfg):
    return Contexto.criar(fazer_config(tmp_path, **cfg), MetadadosService(online=False))


def test_limite_geral_http_429_com_retry_after(tmp_path):
    c = _contexto(tmp_path, limite_geral_min=60)  # rajada = 60
    with _cliente(c) as cl:
        respostas = [cl.get("/robots.txt", headers={"cf-connecting-ip": "1.1.1.1"})
                     for _ in range(61)]
        assert all(r.status_code == 200 for r in respostas[:60])
        assert respostas[60].status_code == 429
        assert int(respostas[60].headers["retry-after"]) >= 1
        # outro IP não é afetado
        assert cl.get("/robots.txt", headers={"cf-connecting-ip": "2.2.2.2"}).status_code == 200
        # /saude e /static não contam
        assert cl.get("/saude", headers={"cf-connecting-ip": "1.1.1.1"}).status_code == 200
        r = cl.get("/api/livros", headers={"cf-connecting-ip": "1.1.1.1"})
        assert r.status_code == 429 and "detail" in r.json()
    c.bancos.fechar()


def test_limite_de_download_mais_restrito(tmp_path):
    c = _contexto(tmp_path, limite_download_min=15)  # rajada = 5
    pdf = fazer_pdf(tmp_path / "f" / "a.pdf")
    arq = c.biblioteca.importar(pdf, "a.pdf").arquivo
    with _cliente(c) as cl:
        logar(cl)
        codigos = [cl.get(f"/arquivos/{arq.id}/download").status_code for _ in range(6)]
        assert codigos[:5] == [200] * 5 and codigos[5] == 429
        assert cl.get("/api/livros").status_code == 200  # o resto continua funcionando
    c.bancos.fechar()
