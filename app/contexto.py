"""Monta e guarda todos os serviços da aplicação."""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from app.auth import GerenciadorSessao, LimitadorLogin, LimitadorTaxa
from app.bancos import Bancos
from app.config import Config
from app.servicos.arquivos import ArquivosService
from app.servicos.biblioteca import BibliotecaService
from app.servicos.catalogo import CatalogoService
from app.servicos.entrada import ObservadorEntrada
from app.servicos.metadados import MetadadosService
from app.servicos.verificador import Verificador
from app.storage import StorageLocal


@dataclass
class Contexto:
    config: Config
    bancos: Bancos
    catalogo: CatalogoService
    arquivos: ArquivosService
    metadados: MetadadosService
    biblioteca: BibliotecaService
    verificador: Verificador
    entrada: ObservadorEntrada
    sessao: GerenciadorSessao
    limitador: LimitadorLogin
    taxa_geral: LimitadorTaxa
    taxa_download: LimitadorTaxa
    taxa_upload: LimitadorTaxa

    @classmethod
    def criar(cls, config: Config, metadados: MetadadosService | None = None) -> "Contexto":
        config.criar_pastas()
        bancos = Bancos(config.catalogo_db, config.arquivos_db)
        storage = StorageLocal(config.livros_dir)
        catalogo = CatalogoService(bancos)
        arquivos = ArquivosService(bancos, storage)
        metadados = metadados or MetadadosService(online=config.buscar_metadados_online)
        biblioteca = BibliotecaService(config, catalogo, arquivos, metadados)
        return cls(
            config=config, bancos=bancos, catalogo=catalogo, arquivos=arquivos,
            metadados=metadados, biblioteca=biblioteca,
            verificador=Verificador(catalogo, arquivos),
            entrada=ObservadorEntrada(config.entrada_dir, biblioteca, config.intervalo_entrada_s),
            sessao=GerenciadorSessao(config.chave_secreta, config.sessao_dias),
            limitador=LimitadorLogin(),
            taxa_geral=LimitadorTaxa(config.limite_geral_min, rajada=max(60, config.limite_geral_min // 2)),
            taxa_download=LimitadorTaxa(config.limite_download_min, rajada=max(5, config.limite_download_min // 3)),
            taxa_upload=LimitadorTaxa(config.limite_upload_min, rajada=max(5, config.limite_upload_min // 2)),
        )


def ctx(request: Request) -> Contexto:
    return request.app.state.ctx
