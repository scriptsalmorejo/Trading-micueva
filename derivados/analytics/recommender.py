"""Recomendador de knock-out: dirección, barrera, apalancamiento, escenarios.

Supuestos:
- Barrera = strike (turbo sin buffer). Si el producto tiene buffer, el apalancamiento
  real es algo menor y la pérdida al tocar no es total.
- σ: la implícita si se introduce; si no, la mayor entre realizada 30 d y 1 año.
- Escenarios: el subyacente acaba en S·(1+m) al horizonte, con la barrera ya
  financiada. "KO al final" solo mira el precio final; un knock-out en el camino es
  posible aunque el precio final quede lejos (eso lo mide P(KO)).
- Escenarios sin variación del tipo de cambio.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Sequence

from analytics.barrier import (HORIZON_TRADING_DAYS, HORIZONS, barrier_at_horizon,
                               distance, is_beyond, leverage, prob_knockout, solve_barrier)
from analytics.empirical import EmpiricalResult, empirical_touch_rate
from analytics.trend import TrendSignal, trend_signal
from analytics.volatility import VolEstimate, estimate_vol
from core.config import COMMISSION_EUR, DEFAULT_BID_ASK_SPREAD, FinancingConfig
from core.models import DailyBar, Direction
from data.provider import DataProvider

SCENARIO_MOVES = [m / 100 for m in range(-30, 31, 5)]
RANGE_SAFER_FACTOR = 0.8      # el rango va de la barrera para p a la de 0,8·p


@dataclass
class Scenario:
    move: float
    underlying: float
    barrier: float
    knocked_out: bool
    product_return: float
    pnl_eur: float


@dataclass
class Recommendation:
    ticker: str
    as_of: date
    horizon: str
    days: int
    target_p: float
    amount_eur: float
    S: float
    direction: Direction
    trend: TrendSignal
    direction_forced: bool
    vol: VolEstimate
    barrier_today: float
    barrier_horizon: float
    distance: float
    leverage: float
    p_knockout: float
    range_low: float
    range_high: float
    scenarios: list[Scenario] = field(default_factory=list)
    empirical: EmpiricalResult | None = None

    @property
    def tr_text(self) -> str:
        d = "Long" if self.direction is Direction.LONG else "Short"
        return (f"En Trade Republic busca: Derivados → Knock-out → {d} → barrera entre "
                f"{self.range_low:,.2f} y {self.range_high:,.2f}")


def build_scenarios(S: float, B0: float, BT: float, direction: Direction, amount: float,
                    spread: float, commission: float) -> list[Scenario]:
    long_ = Direction(direction) is Direction.LONG
    v0 = (S - B0) if long_ else (B0 - S)
    out = []
    for m in SCENARIO_MOVES:
        ST = S * (1 + m)
        ko = is_beyond(ST, BT, direction)
        vT = 0.0 if ko else ((ST - BT) if long_ else (BT - ST))
        if ko:
            ret, pnl = -1.0, -amount - commission
        else:
            ret = vT * (1 - spread / 2) / (v0 * (1 + spread / 2)) - 1
            pnl = amount * ret - 2 * commission
        out.append(Scenario(m, ST, BT, ko, ret, pnl))
    return out


def recommend(bars: Sequence[DailyBar], ticker: str, horizon: str, target_p: float,
              amount_eur: float, implied_vol: float | None = None,
              direction: Direction | None = None,
              financing: FinancingConfig | None = None,
              spread: float = DEFAULT_BID_ASK_SPREAD,
              commission: float = COMMISSION_EUR,
              empirical: bool = True) -> Recommendation:
    if horizon not in HORIZONS:
        raise ValueError(f"Horizonte no válido: {horizon}")
    if amount_eur <= 0:
        raise ValueError("El importe debe ser > 0")
    financing = financing or FinancingConfig()
    closes = [b.close for b in bars]
    S = closes[-1]
    days = HORIZONS[horizon]
    trend = trend_signal(closes)
    dirn = Direction(direction) if direction else trend.direction
    vol = estimate_vol(closes, implied_vol)

    B0, BT = solve_barrier(S, vol.used, days, target_p, dirn, financing)
    B0_safe, _ = solve_barrier(S, vol.used, days, target_p * RANGE_SAFER_FACTOR, dirn, financing)
    lo, hi = sorted((B0, B0_safe))

    rec = Recommendation(
        ticker=ticker, as_of=bars[-1].date, horizon=horizon, days=days, target_p=target_p,
        amount_eur=amount_eur, S=S, direction=dirn, trend=trend,
        direction_forced=direction is not None and Direction(direction) is not trend.direction,
        vol=vol, barrier_today=B0, barrier_horizon=BT, distance=distance(S, B0, dirn),
        leverage=leverage(S, B0, dirn),
        p_knockout=prob_knockout(S, B0, vol.used, days, dirn, financing),
        range_low=lo, range_high=hi,
        scenarios=build_scenarios(S, B0, BT, dirn, amount_eur, spread, commission))
    if empirical:
        rec.empirical = empirical_touch_rate(bars, rec.distance, HORIZON_TRADING_DAYS[horizon],
                                             dirn, financing)
    return rec


def fetch_and_recommend(provider: DataProvider, ticker: str, horizon: str, target_p: float,
                        amount_eur: float, on: date | None = None, years: int = 5,
                        **kwargs) -> Recommendation:
    on = on or date.today()
    bars = provider.get_history(ticker, on - timedelta(days=365 * years + 5), on)
    if len(bars) < 64:
        raise ValueError(f"Pocos datos de {ticker} ({len(bars)} sesiones)")
    return recommend(bars, ticker, horizon, target_p, amount_eur, **kwargs)
