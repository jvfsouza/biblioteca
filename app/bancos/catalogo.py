"""Banco 1 — catálogo de livros (catalogo.db).

Não guarda nada sobre onde os arquivos estão: só o `localizacao_id`,
que é resolvido pelo banco de arquivos.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (Boolean, Column, DateTime, ForeignKey, Integer, String,
                        Table, Text)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.util import agora, normalizar


class BaseCatalogo(DeclarativeBase):
    pass


livro_autor = Table(
    "livro_autor",
    BaseCatalogo.metadata,
    Column("livro_id", String(36), ForeignKey("livros.id", ondelete="CASCADE"), primary_key=True),
    Column("autor_id", Integer, ForeignKey("autores.id", ondelete="CASCADE"), primary_key=True),
    Column("ordem", Integer, nullable=False, default=0),
)

livro_categoria = Table(
    "livro_categoria",
    BaseCatalogo.metadata,
    Column("livro_id", String(36), ForeignKey("livros.id", ondelete="CASCADE"), primary_key=True),
    Column("categoria_id", Integer, ForeignKey("categorias.id", ondelete="CASCADE"), primary_key=True),
)


livro_tag = Table(
    "livro_tag",
    BaseCatalogo.metadata,
    Column("livro_id", String(36), ForeignKey("livros.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", Integer, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
)


class Tag(BaseCatalogo):
    """Etiqueta pessoal livre (ex.: "lido", "favorito", "faculdade"), diferente de categoria."""
    __tablename__ = "tags"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(60), unique=True)
    nome_busca: Mapped[str] = mapped_column(String(60), index=True)

    livros: Mapped[list["Livro"]] = relationship(secondary=livro_tag, back_populates="tags")

    @property
    def tom(self) -> int:
        """Matiz estável (0-359) derivado do nome, para colorir a etiqueta."""
        return sum(ord(c) * (i + 7) for i, c in enumerate(self.nome_busca)) % 360


class Autor(BaseCatalogo):
    __tablename__ = "autores"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(300), unique=True)
    nome_busca: Mapped[str] = mapped_column(String(300), index=True)

    livros: Mapped[list["Livro"]] = relationship(secondary=livro_autor, back_populates="autores")


class Categoria(BaseCatalogo):
    __tablename__ = "categorias"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(200), unique=True)
    nome_busca: Mapped[str] = mapped_column(String(200), index=True)

    livros: Mapped[list["Livro"]] = relationship(secondary=livro_categoria, back_populates="categorias")


class Livro(BaseCatalogo):
    __tablename__ = "livros"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    titulo: Mapped[str] = mapped_column(String(500))
    subtitulo: Mapped[str | None] = mapped_column(String(500))
    isbn: Mapped[str | None] = mapped_column(String(13), index=True)
    ano: Mapped[int | None] = mapped_column(Integer, index=True)
    editora: Mapped[str | None] = mapped_column(String(300))
    idioma: Mapped[str | None] = mapped_column(String(20), index=True)
    sinopse: Mapped[str | None] = mapped_column(Text)
    capa_url: Mapped[str | None] = mapped_column(String(1000))
    tem_capa: Mapped[bool] = mapped_column(Boolean, default=False)
    # Referência ao grupo de arquivos no banco 2 (arquivos.db).
    localizacao_id: Mapped[str | None] = mapped_column(String(36), index=True)
    # Formatos disponíveis (cópia desnormalizada para filtrar sem consultar o banco 2).
    formatos: Mapped[str] = mapped_column(String(100), default="")
    # Texto normalizado (sem acento/minúsculo) para busca.
    busca: Mapped[str] = mapped_column(Text, default="")
    ordem_autor: Mapped[str] = mapped_column(String(300), default="", index=True)
    ordem_titulo: Mapped[str] = mapped_column(String(500), default="", index=True)
    excluido: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    excluido_em: Mapped[datetime | None] = mapped_column(DateTime)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, index=True)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime, default=agora, onupdate=agora)

    autores: Mapped[list[Autor]] = relationship(
        secondary=livro_autor, back_populates="livros", order_by=livro_autor.c.ordem, lazy="selectin")
    categorias: Mapped[list[Categoria]] = relationship(
        secondary=livro_categoria, back_populates="livros", lazy="selectin")
    tags: Mapped[list[Tag]] = relationship(
        secondary=livro_tag, back_populates="livros", lazy="selectin", order_by=Tag.nome_busca)

    def atualizar_campos_busca(self) -> None:
        nomes_autores = [a.nome for a in self.autores]
        self.busca = normalizar(" ".join(filter(None, [
            self.titulo, self.subtitulo, self.isbn, self.editora, *nomes_autores,
            *[t.nome for t in self.tags],
        ])))
        self.ordem_titulo = normalizar(self.titulo)
        self.ordem_autor = normalizar(nomes_autores[0]) if nomes_autores else "~"

    @property
    def lista_formatos(self) -> list[str]:
        return [f for f in self.formatos.split(",") if f]
