"""Configuração carregada de variáveis de ambiente e do arquivo .env."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _carregar_dotenv(caminho: Path) -> None:
    """Lê um .env simples (CHAVE=valor) sem sobrescrever variáveis já definidas."""
    if not caminho.exists():
        return
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        valor = valor.strip().strip('"').strip("'")
        os.environ.setdefault(chave.strip(), valor)


def _bool(valor: str | None, padrao: bool) -> bool:
    if valor is None:
        return padrao
    return valor.strip().lower() in {"1", "true", "sim", "yes", "on"}


@dataclass
class Config:
    dados_dir: Path
    entrada_dir: Path
    usuario: str
    senha_hash: str
    chave_secreta: str
    sessao_dias: int = 30
    max_upload_mb: int = 100
    cookie_seguro: bool = True
    observar_entrada: bool = True
    intervalo_entrada_s: int = 10
    buscar_metadados_online: bool = True
    # Rate limit por IP (requisições por minuto). 0 desativa.
    limite_geral_min: int = 240
    limite_download_min: int = 30
    limite_upload_min: int = 20
    formatos: tuple[str, ...] = field(default=("pdf", "epub", "mobi", "azw3"))

    @property
    def catalogo_db(self) -> Path:
        return self.dados_dir / "catalogo.db"

    @property
    def arquivos_db(self) -> Path:
        return self.dados_dir / "arquivos.db"

    @property
    def livros_dir(self) -> Path:
        return self.dados_dir / "livros"

    @property
    def capas_dir(self) -> Path:
        return self.dados_dir / "capas"

    @property
    def tmp_dir(self) -> Path:
        return self.dados_dir / "tmp"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    def criar_pastas(self) -> None:
        for p in (self.dados_dir, self.livros_dir, self.capas_dir, self.tmp_dir,
                  self.entrada_dir, self.entrada_dir / "erros"):
            p.mkdir(parents=True, exist_ok=True)


def carregar_config() -> Config:
    _carregar_dotenv(RAIZ / ".env")
    e = os.environ
    dados = Path(e.get("BIBLIO_DADOS_DIR", RAIZ / "dados"))
    entrada = Path(e.get("BIBLIO_ENTRADA_DIR", RAIZ / "entrada"))
    return Config(
        dados_dir=dados,
        entrada_dir=entrada,
        usuario=e.get("BIBLIO_USUARIO", "admin"),
        senha_hash=e.get("BIBLIO_SENHA_HASH", ""),
        chave_secreta=e.get("BIBLIO_CHAVE_SECRETA", ""),
        sessao_dias=int(e.get("BIBLIO_SESSAO_DIAS", "30")),
        max_upload_mb=int(e.get("BIBLIO_MAX_UPLOAD_MB", "100")),
        cookie_seguro=_bool(e.get("BIBLIO_COOKIE_SEGURO"), True),
        observar_entrada=_bool(e.get("BIBLIO_OBSERVAR_ENTRADA"), True),
        intervalo_entrada_s=int(e.get("BIBLIO_INTERVALO_ENTRADA_S", "10")),
        buscar_metadados_online=_bool(e.get("BIBLIO_METADADOS_ONLINE"), True),
        limite_geral_min=int(e.get("BIBLIO_LIMITE_GERAL_MIN", "240")),
        limite_download_min=int(e.get("BIBLIO_LIMITE_DOWNLOAD_MIN", "30")),
        limite_upload_min=int(e.get("BIBLIO_LIMITE_UPLOAD_MIN", "20")),
    )
