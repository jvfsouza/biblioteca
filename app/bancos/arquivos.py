"""Banco 2 — arquivos (arquivos.db).

Cada linha é um arquivo físico. Várias linhas podem compartilhar o mesmo
`localizacao_id` (um por formato do mesmo livro).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.util import agora


class BaseArquivos(DeclarativeBase):
    pass


class Arquivo(BaseArquivos):
    __tablename__ = "arquivos"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    localizacao_id: Mapped[str] = mapped_column(String(36), index=True)
    storage_key: Mapped[str] = mapped_column(String(500), unique=True)
    formato: Mapped[str] = mapped_column(String(10))
    nome_original: Mapped[str | None] = mapped_column(String(500))
    tamanho_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    excluido: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    excluido_em: Mapped[datetime | None] = mapped_column(DateTime)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)


class ProgressoLeitura(BaseArquivos):
    """Posição de leitura por arquivo (página do PDF ou CFI do EPUB).

    Tabela nova: `create_all` a cria em bancos existentes sem migração."""
    __tablename__ = "progresso_leitura"
    arquivo_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    posicao: Mapped[str] = mapped_column(String(500))
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora)
