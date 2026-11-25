"""Verificação de consistência entre catalogo.db, arquivos.db e o storage. Só relata."""
from __future__ import annotations

from dataclasses import dataclass, field

from app.servicos.arquivos import ArquivosService
from app.servicos.catalogo import CatalogoService
from app.util import agora, sha256_arquivo


@dataclass
class Problema:
    tipo: str
    descricao: str
    livro_id: str | None = None
    arquivo_id: str | None = None


@dataclass
class Relatorio:
    gerado_em: str
    total_livros_com_arquivo: int = 0
    total_arquivos: int = 0
    problemas: list[Problema] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problemas


class Verificador:
    def __init__(self, catalogo: CatalogoService, arquivos: ArquivosService):
        self.catalogo = catalogo
        self.arquivos = arquivos

    def executar(self, checar_hash: bool = False) -> Relatorio:
        rel = Relatorio(gerado_em=agora().isoformat(timespec="seconds"))
        locs_catalogo = self.catalogo.todas_localizacoes()
        todos = self.arquivos.todos()
        rel.total_livros_com_arquivo = len(locs_catalogo)
        rel.total_arquivos = len(todos)

        por_loc: dict[str, list] = {}
        for a in todos:
            por_loc.setdefault(a.localizacao_id, []).append(a)

        # 1. livro aponta para localização sem nenhum arquivo
        for loc, (livro_id, excluido) in locs_catalogo.items():
            ativos = [a for a in por_loc.get(loc, []) if not a.excluido]
            if not por_loc.get(loc):
                rel.problemas.append(Problema(
                    "livro_sem_arquivo", f"localizacao_id {loc} não existe em arquivos.db",
                    livro_id=livro_id))
            elif not excluido and not ativos:
                rel.problemas.append(Problema(
                    "livro_sem_arquivo_ativo", "todos os arquivos do livro estão na lixeira",
                    livro_id=livro_id))

        # 2. arquivos cujo localizacao_id nenhum livro usa
        for loc, arqs in por_loc.items():
            if loc not in locs_catalogo:
                for a in arqs:
                    rel.problemas.append(Problema(
                        "arquivo_orfao", f"nenhum livro usa localizacao_id {loc}", arquivo_id=a.id))

        # 3. registro sem arquivo físico / 4. hash diferente
        keys_registradas = set()
        for a in todos:
            keys_registradas.add(a.storage_key)
            if not self.arquivos.storage.existe(a.storage_key):
                rel.problemas.append(Problema(
                    "arquivo_ausente", f"{a.storage_key} não existe no storage", arquivo_id=a.id))
            elif checar_hash and sha256_arquivo(self.arquivos.caminho(a)) != a.sha256:
                rel.problemas.append(Problema(
                    "arquivo_corrompido", f"sha256 de {a.storage_key} não confere", arquivo_id=a.id))

        # 5. arquivos no storage sem registro
        for key in self.arquivos.storage.listar_keys():
            if key not in keys_registradas:
                rel.problemas.append(Problema("arquivo_nao_registrado",
                                              f"{key} está no storage mas não em arquivos.db"))
        return rel
