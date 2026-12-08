"""Knock-out open-end (Turbo / Mini Future) Long y Short.

Modelo:
- Valor = max(0, (S − K) × ratio) en Long; max(0, (K − S) × ratio) en Short.
- Barrera = K × (1 ± buffer). Long: por encima del strike; Short: por debajo.
- Cada día natural el strike se ajusta multiplicativamente:
    Long : K ← K × (1 + (base + spread)/365)
    Short: K ← K × (1 + (base − spread)/365)
- Dividendo (opcional, día ex): K ← K − dividendo (ambas direcciones).
- Knock-out con el mínimo (Long) o máximo (Short) del día.
- Valor residual tras knock-out (aproximación): precio de liquidación = barrera,
  o la apertura si el día abre ya más allá de la barrera (gap). Si no hay buffer
  el residual es 0.
"""
from __future__ import annotations

from datetime import date

from core.config import DEFAULT_BID_ASK_SPREAD, FinancingConfig
from core.models import DailyBar, Direction, Event
from products.base import Product


class KnockOut(Product):
    def __init__(self, direction: Direction, strike: float, ratio: float = 0.1,
                 barrier_buffer_pct: float = 0.0,
                 financing: FinancingConfig | None = None,
                 spread_pct: float = DEFAULT_BID_ASK_SPREAD):
        super().__init__(ratio, spread_pct)
        if strike <= 0:
            raise ValueError("strike debe ser > 0")
        if not 0 <= barrier_buffer_pct < 0.5:
            raise ValueError("barrier_buffer_pct debe estar en [0, 0.5)")
        self.direction = Direction(direction)
        self.strike = float(strike)
        self.barrier_buffer_pct = barrier_buffer_pct
        self.financing = financing or FinancingConfig()
        self.knockout_date: date | None = None

    # --- barrera ------------------------------------------------------------
    @property
    def barrier(self) -> float:
        if self.direction is Direction.LONG:
            return self.strike * (1 + self.barrier_buffer_pct)
        return self.strike * (1 - self.barrier_buffer_pct)

    def intrinsic(self, S: float) -> float:
        if self.direction is Direction.LONG:
            return max(0.0, (S - self.strike) * self.ratio)
        return max(0.0, (self.strike - S) * self.ratio)

    def price(self, S: float, t: date | None = None) -> float:
        if self.terminated:
            return self.settlement_value or 0.0
        return self.intrinsic(S)

    def leverage(self, S: float) -> float:
        """Apalancamiento = S × ratio / valor del producto."""
        value = self.price(S)
        return float("inf") if value <= 0 else S * self.ratio / value

    def distance_to_barrier(self, S: float) -> float:
        """Distancia relativa del subyacente a la barrera (positiva = margen)."""
        if self.direction is Direction.LONG:
            return (S - self.barrier) / S
        return (self.barrier - S) / S

    # --- eventos diarios ---------------------------------------------------
    def is_knocked_out(self, low: float, high: float) -> bool:
        if self.direction is Direction.LONG:
            return low <= self.barrier
        return high >= self.barrier

    def daily_rate(self) -> float:
        if self.direction is Direction.LONG:
            return self.financing.long_daily_rate()
        return self.financing.short_daily_rate()

    def adjust_strike(self, days: int = 1) -> float:
        """Aplica `days` días naturales de financiación. Devuelve el nuevo strike."""
        if days < 0:
            raise ValueError("days debe ser >= 0")
        self.strike *= (1 + self.daily_rate()) ** days
        return self.strike

    def daily_update(self, bar: DailyBar, days_elapsed: int = 1,
                     dividend: float = 0.0, **kwargs) -> list[Event]:
        """Nuevo día: 1) financiación, 2) dividendo, 3) comprobación de barrera."""
        if self.terminated:
            return []
        events: list[Event] = []
        old = self.strike
        self.adjust_strike(days_elapsed)
        events.append(Event(bar.date, "financing",
                            f"Strike {old:.4f} → {self.strike:.4f} ({days_elapsed} d)",
                            {"old_strike": old, "new_strike": self.strike}))
        if dividend:
            old = self.strike
            self.strike -= dividend
            events.append(Event(bar.date, "dividend",
                                f"Dividendo {dividend:.4f}: strike {old:.4f} → {self.strike:.4f}",
                                {"dividend": dividend}))
        if self.is_knocked_out(bar.low, bar.high):
            settle_px = self._settlement_price(bar)
            self.settlement_value = self.intrinsic(settle_px)
            self.terminated = True
            self.knockout_date = bar.date
            events.append(Event(bar.date, "knock_out",
                                f"Knock-out: barrera {self.barrier:.4f} tocada "
                                f"(mín {bar.low:.4f} / máx {bar.high:.4f}); "
                                f"residual {self.settlement_value:.4f}",
                                {"barrier": self.barrier, "settle_price": settle_px,
                                 "residual": self.settlement_value}))
        return events

    def _settlement_price(self, bar: DailyBar) -> float:
        if self.direction is Direction.LONG:
            return min(self.barrier, bar.open)   # gap a la baja: peor precio
        return max(self.barrier, bar.open)

    def describe(self) -> str:
        d = "Long" if self.direction is Direction.LONG else "Short"
        return (f"Knock-out {d} strike {self.strike:.2f} barrera {self.barrier:.2f} "
                f"ratio {self.ratio}")
