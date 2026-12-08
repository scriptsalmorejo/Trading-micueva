"""Validación empírica: ¿en qué % de ventanas históricas se habría tocado la barrera?

Para cada sesión i (inicio de ventana) se coloca una barrera a la misma distancia
relativa del cierre de i, se mueve con la financiación cada día natural y se comprueba
con los mínimos (Long) o máximos (Short) de las `window` sesiones siguientes.
Las ventanas se solapan: no son independientes (n efectivo ≈ n / window).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from core.config import FinancingConfig
from core.models import DailyBar, Direction
from analytics.barrier import daily_rate


@dataclass(frozen=True)
class EmpiricalResult:
    touched: int
    windows: int
    window_sessions: int

    @property
    def rate(self) -> float:
        return self.touched / self.windows if self.windows else float("nan")

    @property
    def effective_windows(self) -> float:
        return self.windows / self.window_sessions


def empirical_touch_rate(bars: Sequence[DailyBar], dist: float, window: int,
                         direction: Direction,
                         financing: FinancingConfig | None = None) -> EmpiricalResult:
    if not 0 < dist < 1:
        raise ValueError("dist debe estar en (0, 1)")
    direction = Direction(direction)
    rate = daily_rate(direction, financing or FinancingConfig())
    long_ = direction is Direction.LONG
    touched = windows = 0
    for i in range(len(bars) - window):
        b0 = bars[i]
        B0 = b0.close * (1 - dist) if long_ else b0.close * (1 + dist)
        windows += 1
        for b in bars[i + 1:i + 1 + window]:
            B = B0 * (1 + rate) ** (b.date - b0.date).days
            if (b.low <= B) if long_ else (b.high >= B):
                touched += 1
                break
    return EmpiricalResult(touched, windows, window)
