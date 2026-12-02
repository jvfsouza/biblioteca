"""Operações no banco 2 (arquivos) e no storage. Único módulo que sabe onde os arquivos estão."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from app.bancos import Bancos
from app.bancos.arquivos import Arquivo, ProgressoLeitura
from app.storage import Storage
from app.util import agora, novo_id


class ArquivoNaoEncontrado(Exception):
    pass


class ArquivosService:
    def __init__(self, bancos: Bancos, storage: Storage):
        self.bancos = bancos
        self.storage = storage

    def salvar(self, origem: Path, formato: str, sha256: str, nome_original: str | None,
               localizacao_id: str | None = None) -> Arquivo:
        """Grava no storage e depois no banco. Se o banco falhar, apaga do storage."""
        localizacao_id = localizacao_id or novo_id()
        arquivo_id = novo_id()
        key = f"{localizacao_id[:2]}/{localizacao_id}/{arquivo_id}.{formato}"
        self.storage.salvar(origem, key)
        try:
            with self.bancos.sessao_arquivos() as s:
                arq = Arquivo(id=arquivo_id, localizacao_id=localizacao_id, storage_key=key,
                              formato=formato, nome_original=nome_original,
                              tamanho_bytes=origem.stat().st_size, sha256=sha256)
                s.add(arq)
                s.commit()
                return arq
        except Exception:
            self.storage.remover(key)
            raise

    def desfazer(self, arquivo_id: str) -> None:
        """Remove de verdade (só para desfazer importação que falhou)."""
        with self.bancos.sessao_arquivos() as s:
            arq = s.get(Arquivo, arquivo_id)
            if arq:
                self.storage.remover(arq.storage_key)
                s.delete(arq)
                s.commit()

    def obter(self, arquivo_id: str, incluir_excluidos: bool = False) -> Arquivo:
        with self.bancos.sessao_arquivos() as s:
            arq = s.get(Arquivo, arquivo_id)
        if not arq or (arq.excluido and not incluir_excluidos):
            raise ArquivoNaoEncontrado(arquivo_id)
        return arq

    def listar(self, localizacao_id: str | None, incluir_excluidos: bool = False) -> list[Arquivo]:
        if not localizacao_id:
            return []
        consulta = select(Arquivo).where(Arquivo.localizacao_id == localizacao_id)
        if not incluir_excluidos:
            consulta = consulta.where(Arquivo.excluido.is_(False))
        with self.bancos.sessao_arquivos() as s:
            return list(s.scalars(consulta.order_by(Arquivo.formato, Arquivo.criado_em)))

    def formatos(self, localizacao_id: str | None) -> list[str]:
        return sorted({a.formato for a in self.listar(localizacao_id)})

    def por_sha256(self, sha256: str) -> Arquivo | None:
        with self.bancos.sessao_arquivos() as s:
            return s.scalar(select(Arquivo).where(Arquivo.sha256 == sha256)
                            .order_by(Arquivo.excluido))

    def caminho(self, arq: Arquivo) -> Path:
        return self.storage.caminho_local(arq.storage_key)

    def _marcar(self, consulta, excluido: bool) -> int:
        with self.bancos.sessao_arquivos() as s:
            itens = list(s.scalars(consulta))
            for a in itens:
                a.excluido = excluido
                a.excluido_em = agora() if excluido else None
            s.commit()
            return len(itens)

    def mover_para_lixeira(self, arquivo_id: str) -> Arquivo:
        self.obter(arquivo_id)
        self._marcar(select(Arquivo).where(Arquivo.id == arquivo_id), True)
        return self.obter(arquivo_id, incluir_excluidos=True)

    def restaurar(self, arquivo_id: str) -> Arquivo:
        self.obter(arquivo_id, incluir_excluidos=True)
        self._marcar(select(Arquivo).where(Arquivo.id == arquivo_id), False)
        return self.obter(arquivo_id)

    def mover_grupo_para_lixeira(self, localizacao_id: str | None) -> int:
        if not localizacao_id:
            return 0
        return self._marcar(select(Arquivo).where(
            Arquivo.localizacao_id == localizacao_id, Arquivo.excluido.is_(False)), True)

    def restaurar_grupo(self, localizacao_id: str | None, desde=None) -> int:
        """Restaura os arquivos do grupo. Com `desde`, só os excluídos a partir desse momento
        (para não ressuscitar formatos que já estavam na lixeira antes do livro)."""
        if not localizacao_id:
            return 0
        consulta = select(Arquivo).where(Arquivo.localizacao_id == localizacao_id,
                                         Arquivo.excluido.is_(True))
        if desde is not None:
            consulta = consulta.where(Arquivo.excluido_em >= desde)
        return self._marcar(consulta, False)

    def listar_excluidos(self) -> list[Arquivo]:
        with self.bancos.sessao_arquivos() as s:
            return list(s.scalars(select(Arquivo).where(Arquivo.excluido.is_(True))
                                  .order_by(Arquivo.excluido_em.desc())))

    def todos(self) -> list[Arquivo]:
        with self.bancos.sessao_arquivos() as s:
            return list(s.scalars(select(Arquivo)))

    # ---------- progresso de leitura ----------
    def obter_progresso(self, arquivo_id: str) -> ProgressoLeitura | None:
        with self.bancos.sessao_arquivos() as s:
            return s.get(ProgressoLeitura, arquivo_id)

    def salvar_progresso(self, arquivo_id: str, posicao: str) -> ProgressoLeitura:
        with self.bancos.sessao_arquivos() as s:
            p = s.get(ProgressoLeitura, arquivo_id)
            if p is None:
                p = ProgressoLeitura(arquivo_id=arquivo_id, posicao=posicao)
                s.add(p)
            p.posicao = posicao
            p.atualizado_em = agora()
            s.commit()
            return p
