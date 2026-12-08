"""Volatilidades realizadas y elección de la σ que usa el modelo."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from core.mathutils import realized_vol

SESSIONS_30D = 21     # ≈ 30 días naturales
SESSIONS_1Y = 252


@dataclass(frozen=True)
class VolEstimate:
    vol_30d: float
    vol_1y: float | None
    implied: float | None
    used: float
    source: str


def estimate_vol(closes: Sequence[float], implied: float | None = None) -> VolEstimate:
    v30 = realized_vol(closes, SESSIONS_30D)
    v1y = realized_vol(closes, SESSIONS_1Y) if len(closes) > SESSIONS_1Y else None
    if implied:
        if implied <= 0:
            raise ValueError("La volatilidad implícita debe ser > 0")
        return VolEstimate(v30, v1y, implied, implied, "implícita (manual)")
    if v1y is None or v30 >= v1y:
        return VolEstimate(v30, v1y, None, v30, "realizada 30 d (la mayor)")
    return VolEstimate(v30, v1y, None, v1y, "realizada 1 año (la mayor)")
