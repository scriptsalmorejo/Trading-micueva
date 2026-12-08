"""Dirección sugerida por tendencia, con su explicación.

Tres señales (+1 alcista / −1 bajista):
  1. Precio frente a SMA50.
  2. SMA50 frente a SMA200.
  3. Rentabilidad de los últimos 3 meses (63 sesiones).
Puntuación 3 o −3: tendencia clara. 1 o −1: tendencia débil (señales mezcladas).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from core.mathutils import sma
from core.models import Direction


@dataclass
class TrendSignal:
    direction: Direction
    score: int
    strength: str                 # "clara" | "débil"
    reasons: list[str] = field(default_factory=list)
    sma50: float | None = None
    sma200: float | None = None
    ret_3m: float | None = None

    def summary(self) -> str:
        d = "Long" if self.direction is Direction.LONG else "Short"
        return f"{d} (tendencia {self.strength}, puntuación {self.score:+d})"


def trend_signal(closes: Sequence[float]) -> TrendSignal:
    if len(closes) < 64:
        raise ValueError("Se necesitan al menos 64 cierres para la tendencia")
    S = closes[-1]
    score, reasons = 0, []
    s50 = s200 = None

    if len(closes) >= 50:
        s50 = sma(closes, 50)
        up = S > s50
        score += 1 if up else -1
        reasons.append(f"Precio {S:.2f} {'por encima' if up else 'por debajo'} de la SMA50 "
                       f"({s50:.2f}): {'+1' if up else '−1'}")
    if len(closes) >= 200:
        s200 = sma(closes, 200)
        up = s50 > s200
        score += 1 if up else -1
        reasons.append(f"SMA50 {'por encima' if up else 'por debajo'} de la SMA200 "
                       f"({s200:.2f}): {'+1' if up else '−1'}")
    else:
        reasons.append("Sin 200 sesiones de historia: no se usa SMA50 vs SMA200")

    r3 = S / closes[-64] - 1
    score += 1 if r3 > 0 else -1
    reasons.append(f"Rentabilidad a 3 meses {r3:+.1%}: {'+1' if r3 > 0 else '−1'}")

    n_signals = 3 if s200 is not None else 2
    direction = Direction.LONG if score > 0 else Direction.SHORT
    if score == 0:   # solo posible con 2 señales empatadas: decide la de 3 meses
        direction = Direction.LONG if r3 > 0 else Direction.SHORT
        reasons.append("Empate: decide la rentabilidad a 3 meses")
    strength = "clara" if abs(score) == n_signals else "débil"
    if strength == "débil":
        reasons.append("Señales mezcladas: considera esperar o reducir importe")
    return TrendSignal(direction, score, strength, reasons, s50, s200, r3)
