"""Funções utilitárias compartilhadas."""
from __future__ import annotations

import hashlib
import re
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path


def agora() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def novo_id() -> str:
    return str(uuid.uuid4())


def normalizar(texto: str | None) -> str:
    """Minúsculas, sem acentos e com espaços simples — usado na busca."""
    if not texto:
        return ""
    t = unicodedata.normalize("NFKD", texto)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", t.lower()).strip()


def limpar_isbn(isbn: str | None) -> str | None:
    if not isbn:
        return None
    s = re.sub(r"[^0-9Xx]", "", isbn).upper()
    return s if len(s) in (10, 13) else None


def sha256_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def nome_arquivo_seguro(texto: str, limite: int = 120) -> str:
    """Nome amigável para download: sem caracteres proibidos no Windows."""
    t = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", texto)
    t = re.sub(r"\s+", " ", t).strip(" .")
    return (t[:limite].rstrip(" .")) or "livro"


def detectar_formato(caminho: Path, nome_original: str = "") -> str | None:
    """Identifica o formato pelo conteúdo do arquivo (não confia só na extensão)."""
    with open(caminho, "rb") as f:
        cabecalho = f.read(128)
    if cabecalho.startswith(b"%PDF-"):
        return "pdf"
    if cabecalho.startswith(b"PK\x03\x04") and b"mimetypeapplication/epub+zip" in cabecalho[:80]:
        return "epub"
    if len(cabecalho) >= 68 and cabecalho[60:68] == b"BOOKMOBI":
        ext = Path(nome_original).suffix.lower().lstrip(".")
        return "azw3" if ext in ("azw3", "azw", "kf8") else "mobi"
    return None
