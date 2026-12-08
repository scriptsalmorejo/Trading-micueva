"""Comprobador de una posición real de knock-out.

Entradas: barrera actual, dirección, precio de compra del certificado (€) y, opcional,
el ratio para estimar el valor actual y el P&L. El precio del subyacente y la σ vienen
de los datos. Se asume barrera = strike y se mueve con la financiación.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Sequence

from analytics.barrier import HORIZONS, distance, is_beyond, leverage, prob_knockout
from analytics.volatility import VolEstimate, estimate_vol
from core.config import FinancingConfig
from core.models import DailyBar, Direction

ALERT_THRESHOLD_1M = 0.50


@dataclass
class CheckResult:
    as_of: date
    S: float
    barrier: float
    direction: Direction
    vol: VolEstimate
    distance: float
    leverage: float | None
    p_knockout: dict[str, float] = field(default_factory=dict)
    est_value_eur: float | None = None
    pnl_pct: float | None = None
    alert: bool = False
    messages: list[str] = field(default_factory=list)


def check_position(bars: Sequence[DailyBar], barrier: float, direction: Direction,
                   purchase_price_eur: float, ratio: float | None = None, fx: float = 1.0,
                   implied_vol: float | None = None,
                   financing: FinancingConfig | None = None) -> CheckResult:
    direction = Direction(direction)
    if barrier <= 0 or purchase_price_eur <= 0:
        raise ValueError("Barrera y precio de compra deben ser > 0")
    closes = [b.close for b in bars]
    S = closes[-1]
    vol = estimate_vol(closes, implied_vol)
    res = CheckResult(bars[-1].date, S, barrier, direction, vol, distance(S, barrier, direction),
                      None)
    if is_beyond(S, barrier, direction):
        res.p_knockout = {h: 1.0 for h in HORIZONS}
        res.alert = True
        res.messages.append("El último cierre ya está más allá de la barrera: "
                            "el producto probablemente está liquidado.")
        return res
    res.leverage = leverage(S, barrier, direction)
    res.p_knockout = {h: prob_knockout(S, barrier, vol.used, d, direction, financing)
                      for h, d in HORIZONS.items()}
    if ratio:
        intrinsic = (S - barrier if direction is Direction.LONG else barrier - S) * ratio
        res.est_value_eur = intrinsic / fx
        res.pnl_pct = res.est_value_eur / purchase_price_eur - 1
    if res.p_knockout["1 mes"] > ALERT_THRESHOLD_1M:
        res.alert = True
        res.messages.append(f"ALERTA: P(knock-out) a 1 mes = {res.p_knockout['1 mes']:.0%} "
                            f"(> {ALERT_THRESHOLD_1M:.0%}). Valora cerrar o reducir.")
    return res
