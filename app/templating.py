"""Instância Jinja2 compartilhada e filtros de template."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

from fastapi.templating import Jinja2Templates

PASTA = Path(__file__).resolve().parent

templates = Jinja2Templates(directory=str(PASTA / "templates"))


def tamanho_legivel(n: int | None) -> str:
    if n is None:
        return "-"
    for unidade in ("B", "KB", "MB", "GB"):
        if n < 1024 or unidade == "GB":
            return f"{n:.0f} {unidade}" if unidade == "B" else f"{n:.1f} {unidade}".replace(".", ",")
        n /= 1024
    return str(n)


def data_br(d: datetime | None, com_hora: bool = False) -> str:
    if not d:
        return "-"
    return d.strftime("%d/%m/%Y %H:%M" if com_hora else "%d/%m/%Y")


def url_com(params: dict, **alteracoes) -> str:
    """Monta a query string atual trocando alguns parâmetros (ex.: página)."""
    d = {k: v for k, v in {**params, **alteracoes}.items() if v not in (None, "", False)}
    return "?" + urlencode(d) if d else "?"


templates.env.filters["tamanho"] = tamanho_legivel
templates.env.filters["data_br"] = data_br
templates.env.globals["url_com"] = url_com
