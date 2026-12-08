"""Probabilidad de tocar la barrera (modelo log-normal sin tendencia) y su inversa.

    P(tocar) = 2·N(−|ln(S/B_T)| / (σ√T))

B_T es la barrera al final del horizonte, ya movida por la financiación. Usar B_T
(y no la barrera de hoy) es conservador en Long: la barrera sube hacia el precio.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from core.config import DAYS_PER_YEAR, FinancingConfig
from core.mathutils import norm_cdf, norm_ppf
from core.models import Direction

HORIZONS: dict[str, int] = {          # días naturales
    "1 semana": 7,
    "1 mes": 30,
    "3 meses": 91,
    "6 meses": 182,
}
HORIZON_TRADING_DAYS: dict[str, int] = {"1 semana": 5, "1 mes": 21, "3 meses": 63,
                                        "6 meses": 126}


def daily_rate(direction: Direction, financing: FinancingConfig) -> float:
    return (financing.long_daily_rate() if Direction(direction) is Direction.LONG
            else financing.short_daily_rate())


def barrier_at_horizon(B0: float, days: int, direction: Direction,
                       financing: FinancingConfig | None = None) -> float:
    financing = financing or FinancingConfig()
    return B0 * (1 + daily_rate(direction, financing)) ** days


def barrier_today(BT: float, days: int, direction: Direction,
                  financing: FinancingConfig | None = None) -> float:
    financing = financing or FinancingConfig()
    return BT / (1 + daily_rate(direction, financing)) ** days


def prob_touch(S: float, BT: float, sigma: float, T: float) -> float:
    """Probabilidad de tocar el nivel BT antes de T años (BT puede estar arriba o abajo)."""
    if S <= 0 or BT <= 0 or sigma <= 0 or T <= 0:
        raise ValueError("S, B, σ y T deben ser > 0")
    return min(1.0, 2 * norm_cdf(-abs(math.log(S / BT)) / (sigma * math.sqrt(T))))


def is_beyond(S: float, B: float, direction: Direction) -> bool:
    return S <= B if Direction(direction) is Direction.LONG else S >= B


def prob_knockout(S: float, B0: float, sigma: float, days: int, direction: Direction,
                  financing: FinancingConfig | None = None) -> float:
    """P(knock-out) en `days` días naturales para una barrera que hoy está en B0."""
    BT = barrier_at_horizon(B0, days, direction, financing)
    if is_beyond(S, B0, direction) or is_beyond(S, BT, direction):
        return 1.0
    return prob_touch(S, BT, sigma, days / DAYS_PER_YEAR)


def solve_barrier(S: float, sigma: float, days: int, p: float, direction: Direction,
                  financing: FinancingConfig | None = None) -> tuple[float, float]:
    """Barrera que da P(knock-out) = p. Devuelve (barrera hoy, barrera al horizonte)."""
    if not 0 < p < 1:
        raise ValueError("p debe estar en (0, 1)")
    T = days / DAYS_PER_YEAR
    dist = -sigma * math.sqrt(T) * norm_ppf(p / 2)          # |ln(S/B_T)| > 0
    BT = S * math.exp(-dist) if Direction(direction) is Direction.LONG else S * math.exp(dist)
    return barrier_today(BT, days, direction, financing), BT


def leverage(S: float, barrier: float, direction: Direction) -> float:
    """Apalancamiento de un knock-out con barrera = strike (independiente del ratio)."""
    gap = S - barrier if Direction(direction) is Direction.LONG else barrier - S
    if gap <= 0:
        raise ValueError("El precio ya está más allá de la barrera")
    return S / gap


def distance(S: float, barrier: float, direction: Direction) -> float:
    return (S - barrier) / S if Direction(direction) is Direction.LONG else (barrier - S) / S


@dataclass(frozen=True)
class ConePoint:
    day: int
    low: float
    high: float


def sigma_cone(S: float, sigma: float, days: int, n_points: int = 30) -> list[ConePoint]:
    """Cono de ±1σ (log-normal sin tendencia) para dibujar."""
    pts = []
    for k in range(n_points + 1):
        d = round(days * k / n_points)
        s = sigma * math.sqrt(d / DAYS_PER_YEAR)
        pts.append(ConePoint(d, S * math.exp(-s), S * math.exp(s)))
    return pts
