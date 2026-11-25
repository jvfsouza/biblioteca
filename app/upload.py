"""Recebe uploads em disco (em pedaços), respeitando o limite de tamanho."""
from __future__ import annotations

import contextlib
import tempfile
from pathlib import Path
from typing import Iterator

from fastapi import HTTPException, UploadFile

from app.config import Config


@contextlib.contextmanager
def upload_temporario(arquivo: UploadFile, config: Config) -> Iterator[Path]:
    """Grava o upload num arquivo temporário e apaga ao sair."""
    if not arquivo or not arquivo.filename:
        raise HTTPException(400, "Nenhum arquivo enviado.")
    fd, nome = tempfile.mkstemp(dir=config.tmp_dir, suffix=".upload")
    caminho = Path(nome)
    try:
        total = 0
        with open(fd, "wb") as destino:
            while bloco := arquivo.file.read(1024 * 1024):
                total += len(bloco)
                if total > config.max_upload_bytes:
                    raise HTTPException(413, f"Arquivo maior que {config.max_upload_mb} MB. "
                                             "Use a pasta de entrada no PC para arquivos grandes.")
                destino.write(bloco)
        if total == 0:
            raise HTTPException(400, "O arquivo enviado está vazio.")
        yield caminho
    finally:
        caminho.unlink(missing_ok=True)
