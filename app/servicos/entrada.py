"""Observa a pasta de entrada e importa automaticamente os arquivos colocados nela."""
from __future__ import annotations

import logging
import shutil
import threading
import traceback
from pathlib import Path

from app.servicos.biblioteca import ArquivoDuplicado, BibliotecaService, ErroImportacao
from app.util import agora

log = logging.getLogger(__name__)


class ObservadorEntrada:
    def __init__(self, pasta: Path, biblioteca: BibliotecaService, intervalo_s: int = 10):
        self.pasta = pasta
        self.erros = pasta / "erros"
        self.biblioteca = biblioteca
        self.intervalo_s = intervalo_s
        self._vistos: dict[Path, tuple[int, float]] = {}
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def iniciar(self) -> None:
        self.erros.mkdir(parents=True, exist_ok=True)
        self._thread = threading.Thread(target=self._loop, name="observador-entrada", daemon=True)
        self._thread.start()

    def parar(self) -> None:
        self._parar.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._parar.wait(self.intervalo_s):
            try:
                self.varrer()
            except Exception:
                log.exception("Erro ao varrer a pasta de entrada")

    def _candidatos(self) -> list[Path]:
        return sorted(p for p in self.pasta.iterdir()
                      if p.is_file() and not p.name.startswith((".", "~"))
                      and not p.name.endswith((".log", ".part", ".crdownload", ".tmp")))

    def varrer(self, forcar: bool = False) -> list[dict]:
        """Importa arquivos estáveis (tamanho igual desde a varredura anterior).
        `forcar=True` ignora a checagem de estabilidade (usado pelo CLI e testes)."""
        resultados = []
        with self._lock:
            atuais = set()
            for p in self._candidatos():
                atuais.add(p)
                try:
                    st = p.stat()
                except OSError:
                    continue
                assinatura = (st.st_size, st.st_mtime)
                if not forcar and self._vistos.get(p) != assinatura:
                    self._vistos[p] = assinatura  # espera a próxima varredura
                    continue
                self._vistos.pop(p, None)
                resultados.append(self._processar(p))
            for p in list(self._vistos):
                if p not in atuais:
                    self._vistos.pop(p, None)
        return resultados

    def _processar(self, p: Path) -> dict:
        try:
            r = self.biblioteca.importar(p, p.name)
            p.unlink()
            log.info("Importado da pasta de entrada: %s -> %s", p.name, r.livro.titulo)
            return {"arquivo": p.name, "ok": True, "livro_id": r.livro.id, "titulo": r.livro.titulo}
        except ArquivoDuplicado as e:
            self._mover_para_erros(p, str(e))
            return {"arquivo": p.name, "ok": False, "erro": str(e)}
        except ErroImportacao as e:
            self._mover_para_erros(p, str(e))
            return {"arquivo": p.name, "ok": False, "erro": str(e)}
        except Exception as e:
            self._mover_para_erros(p, f"{e}\n\n{traceback.format_exc()}")
            log.exception("Falha ao importar %s", p.name)
            return {"arquivo": p.name, "ok": False, "erro": str(e)}

    def _mover_para_erros(self, p: Path, motivo: str) -> None:
        destino = self.erros / p.name
        if destino.exists():
            destino = self.erros / f"{p.stem}-{agora():%Y%m%d%H%M%S}{p.suffix}"
        try:
            shutil.move(str(p), destino)
            destino.with_name(destino.name + ".log").write_text(
                f"{agora().isoformat(timespec='seconds')}\n{motivo}\n", encoding="utf-8")
        except OSError:
            log.exception("Não foi possível mover %s para a pasta de erros", p)
