"""Conexões com os dois bancos SQLite independentes."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.bancos.arquivos import BaseArquivos
from app.bancos.catalogo import BaseCatalogo


def _criar_engine(caminho: Path) -> Engine:
    engine = create_engine(
        f"sqlite:///{caminho.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _pragmas(conn, _):  # noqa: ANN001
        cur = conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()

    return engine


class Bancos:
    """Agrupa as duas fábricas de sessão. Não existe transação entre elas."""

    def __init__(self, catalogo_db: Path, arquivos_db: Path):
        self.engine_catalogo = _criar_engine(catalogo_db)
        self.engine_arquivos = _criar_engine(arquivos_db)
        BaseCatalogo.metadata.create_all(self.engine_catalogo)
        BaseArquivos.metadata.create_all(self.engine_arquivos)
        self.catalogo = sessionmaker(self.engine_catalogo, expire_on_commit=False)
        self.arquivos = sessionmaker(self.engine_arquivos, expire_on_commit=False)

    def sessao_catalogo(self) -> Session:
        return self.catalogo()

    def sessao_arquivos(self) -> Session:
        return self.arquivos()

    def fechar(self) -> None:
        self.engine_catalogo.dispose()
        self.engine_arquivos.dispose()
