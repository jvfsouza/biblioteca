"""Armazenamento físico dos arquivos.

O resto do sistema só conhece a `storage_key` (ex.: "ab/abcd.../xyz.epub").
Trocar a pasta local por S3/R2 no futuro = escrever outra classe com a mesma interface.
"""
from __future__ import annotations

import shutil
from abc import ABC, abstractmethod
from pathlib import Path


class Storage(ABC):
    @abstractmethod
    def salvar(self, origem: Path, key: str) -> None: ...

    @abstractmethod
    def existe(self, key: str) -> bool: ...

    @abstractmethod
    def remover(self, key: str) -> None: ...

    @abstractmethod
    def caminho_local(self, key: str) -> Path: ...

    @abstractmethod
    def listar_keys(self) -> list[str]: ...


class StorageLocal(Storage):
    def __init__(self, raiz: Path):
        self.raiz = raiz.resolve()
        self.raiz.mkdir(parents=True, exist_ok=True)

    def _resolver(self, key: str) -> Path:
        caminho = (self.raiz / key).resolve()
        if self.raiz not in caminho.parents:
            raise ValueError(f"storage_key inválida: {key!r}")
        return caminho

    def salvar(self, origem: Path, key: str) -> None:
        destino = self._resolver(key)
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_suffix(destino.suffix + ".parcial")
        shutil.copyfile(origem, tmp)
        tmp.replace(destino)

    def existe(self, key: str) -> bool:
        return self._resolver(key).is_file()

    def remover(self, key: str) -> None:
        self._resolver(key).unlink(missing_ok=True)

    def caminho_local(self, key: str) -> Path:
        return self._resolver(key)

    def listar_keys(self) -> list[str]:
        return [p.relative_to(self.raiz).as_posix()
                for p in self.raiz.rglob("*")
                if p.is_file() and not p.name.endswith(".parcial")]
