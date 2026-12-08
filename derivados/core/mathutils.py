"""Utilidades matemáticas puras (sin dependencias externas)."""
from __future__ import annotations

import math
from statistics import NormalDist
from typing import Sequence

from core.config import TRADING_DAYS_PER_YEAR

_N = NormalDist()


def norm_cdf(x: float) -> float:
    return _N.cdf(x)


def norm_pdf(x: float) -> float:
    return _N.pdf(x)


def norm_ppf(p: float) -> float:
    if not 0.0 < p < 1.0:
        raise ValueError("p debe estar en (0, 1)")
    return _N.inv_cdf(p)


def log_returns(closes: Sequence[float]) -> list[float]:
    return [math.log(b / a) for a, b in zip(closes[:-1], closes[1:])]


def realized_vol(closes: Sequence[float], window: int | None = None,
                 periods_per_year: int = TRADING_DAYS_PER_YEAR) -> float:
    """Volatilidad anualizada de los rendimientos log de los últimos `window` días."""
    data = list(closes)
    if window is not None:
        data = data[-(window + 1):]
    rets = log_returns(data)
    if len(rets) < 2:
        raise ValueError("Se necesitan al menos 3 cierres")
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var * periods_per_year)


def sma(values: Sequence[float], window: int) -> float:
    if len(values) < window:
        raise ValueError(f"Faltan datos para SMA{window}")
    return sum(values[-window:]) / window
