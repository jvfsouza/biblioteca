"""Autenticação simples: um usuário, senha com scrypt, sessão em cookie assinado.

Objetivo principal: impedir crawlers e acessos anônimos.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

COOKIE_SESSAO = "biblio_sessao"
_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}


def gerar_hash_senha(senha: str) -> str:
    sal = secrets.token_bytes(16)
    h = hashlib.scrypt(senha.encode("utf-8"), salt=sal, **_SCRYPT)
    return f"scrypt${sal.hex()}${h.hex()}"


def verificar_senha(senha: str, hash_salvo: str) -> bool:
    try:
        algoritmo, sal_hex, h_hex = hash_salvo.split("$")
        if algoritmo != "scrypt":
            return False
        h = hashlib.scrypt(senha.encode("utf-8"), salt=bytes.fromhex(sal_hex), **_SCRYPT)
        return hmac.compare_digest(h.hex(), h_hex)
    except (ValueError, AttributeError):
        return False


class GerenciadorSessao:
    def __init__(self, chave_secreta: str, dias: int):
        self._s = URLSafeTimedSerializer(chave_secreta, salt="biblio-sessao")
        self.max_idade = dias * 24 * 3600

    def criar(self, usuario: str) -> str:
        return self._s.dumps({"u": usuario})

    def validar(self, token: str | None) -> str | None:
        if not token:
            return None
        try:
            return self._s.loads(token, max_age=self.max_idade).get("u")
        except (BadSignature, SignatureExpired, AttributeError):
            return None


class LimitadorLogin:
    """Bloqueia um IP depois de `max_falhas` falhas dentro de `janela_s` segundos."""

    def __init__(self, max_falhas: int = 5, janela_s: int = 15 * 60):
        self.max_falhas = max_falhas
        self.janela_s = janela_s
        self._falhas: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _limpar(self, ip: str, agora: float) -> deque[float]:
        fila = self._falhas[ip]
        while fila and agora - fila[0] > self.janela_s:
            fila.popleft()
        return fila

    def bloqueado(self, ip: str) -> bool:
        with self._lock:
            return len(self._limpar(ip, time.monotonic())) >= self.max_falhas

    def registrar_falha(self, ip: str) -> None:
        with self._lock:
            agora = time.monotonic()
            self._limpar(ip, agora).append(agora)

    def limpar(self, ip: str) -> None:
        with self._lock:
            self._falhas.pop(ip, None)


class LimitadorTaxa:
    """Rate limit por IP (token bucket): `por_minuto` requisições, com rajada de até `rajada`.

    Cada IP tem um balde que enche `por_minuto/60` fichas por segundo até `rajada`.
    Cada requisição gasta uma ficha; sem ficha → 429.
    """

    def __init__(self, por_minuto: int, rajada: int | None = None):
        self.taxa = por_minuto / 60.0
        self.rajada = float(rajada or por_minuto)
        self._baldes: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()
        self._ultima_limpeza = time.monotonic()

    def permitir(self, chave: str) -> tuple[bool, int]:
        """Retorna (permitido, segundos até a próxima ficha)."""
        if self.taxa <= 0:
            return True, 0
        agora = time.monotonic()
        with self._lock:
            fichas, ultimo = self._baldes.get(chave, (self.rajada, agora))
            fichas = min(self.rajada, fichas + (agora - ultimo) * self.taxa)
            if fichas >= 1:
                self._baldes[chave] = (fichas - 1, agora)
                permitido, espera = True, 0
            else:
                self._baldes[chave] = (fichas, agora)
                permitido, espera = False, max(1, int((1 - fichas) / self.taxa + 0.999))
            if agora - self._ultima_limpeza > 300:
                self._limpar(agora)
        return permitido, espera

    def _limpar(self, agora: float) -> None:
        """Remove IPs cujo balde já encheu de novo (inativos), para não crescer sem limite."""
        cheio_em = self.rajada / self.taxa
        self._baldes = {k: v for k, v in self._baldes.items() if agora - v[1] < cheio_em}
        self._ultima_limpeza = agora


def ip_cliente(request) -> str:  # noqa: ANN001
    """IP real: a Cloudflare envia CF-Connecting-IP. Só confiamos nele porque o
    servidor escuta apenas em 127.0.0.1 (todo acesso externo vem pelo túnel)."""
    return (request.headers.get("cf-connecting-ip")
            or (request.client.host if request.client else "desconhecido"))
