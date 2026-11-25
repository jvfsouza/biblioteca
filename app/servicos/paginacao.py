from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")

POR_PAGINA_PADRAO = 24
POR_PAGINA_MAX = 100


@dataclass
class Pagina(Generic[T]):
    itens: list[T]
    pagina: int
    por_pagina: int
    total: int

    @property
    def total_paginas(self) -> int:
        return max(1, math.ceil(self.total / self.por_pagina)) if self.por_pagina else 1

    @property
    def tem_anterior(self) -> bool:
        return self.pagina > 1

    @property
    def tem_proxima(self) -> bool:
        return self.pagina < self.total_paginas

    @property
    def offset(self) -> int:
        return (self.pagina - 1) * self.por_pagina


def normalizar_paginacao(pagina: int | None, por_pagina: int | None) -> tuple[int, int]:
    p = max(1, pagina or 1)
    pp = por_pagina or POR_PAGINA_PADRAO
    pp = max(1, min(POR_PAGINA_MAX, pp))
    return p, pp
