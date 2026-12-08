"""Certificado factor (apalancamiento constante, rebalanceo diario).

Modelo por día (Long, L = apalancamiento, R = precio de referencia del último rebalanceo):
    V ← V × (1 + L × (S/R − 1))          movimiento del subyacente
    V ← V × (1 − c × días/365)           financiación, aplicada al empezar el día
Coste anual c:
    Long : (L − 1)·(base + spread) + fee     se financia (L−1)·V prestado
    Short: −[(L + 1)·base − L·spread − fee]  gana intereses sobre (L+1)·V en caja
           y paga spread sobre el nominal vendido (préstamo de títulos)
Reset intradía: si el subyacente se mueve en contra un `reset_threshold` desde R,
se rebalancea en ese nivel (V se reduce en L·umbral y R pasa a ser ese nivel), lo que
evita que el certificado llegue a 0 salvo gap. Puede haber varios resets el mismo día.

El rebalanceo diario provoca el "volatility decay": +10 % y −10 % en el subyacente
(−1 % total) dan −4 % en un factor 2x, no −2 %.
"""
from __future__ import annotations

from datetime import date

from core.config import DAYS_PER_YEAR, DEFAULT_BID_ASK_SPREAD, FinancingConfig
from core.models import DailyBar, Direction, Event
from products.base import Product


class FactorCertificate(Product):
    def __init__(self, direction: Direction, leverage: float, reference_price: float,
                 initial_value: float = 10.0, reset_threshold: float | None = None,
                 financing: FinancingConfig | None = None, fee: float = 0.01,
                 spread_pct: float = DEFAULT_BID_ASK_SPREAD):
        super().__init__(1.0, spread_pct)
        if not 1 <= leverage <= 10:
            raise ValueError("apalancamiento entre 1x y 10x")
        if reference_price <= 0 or initial_value <= 0:
            raise ValueError("precios deben ser > 0")
        self.direction = Direction(direction)
        self.leverage = float(leverage)
        self.reference_price = float(reference_price)
        self.value = float(initial_value)
        self.reset_threshold = reset_threshold if reset_threshold is not None else 0.5 / leverage
        if not 0 < self.reset_threshold * self.leverage < 1:
            raise ValueError("reset_threshold × apalancamiento debe estar en (0, 1)")
        self.financing = financing or FinancingConfig()
        self.fee = fee

    @property
    def _sign(self) -> int:
        return 1 if self.direction is Direction.LONG else -1

    def annual_cost(self) -> float:
        L, r, s = self.leverage, self.financing.base_rate, self.financing.issuer_spread
        if self.direction is Direction.LONG:
            return (L - 1) * (r + s) + self.fee
        return -((L + 1) * r - L * s - self.fee)

    def _move(self, value: float, ref: float, S: float) -> float:
        return max(0.0, value * (1 + self._sign * self.leverage * (S / ref - 1)))

    def price(self, S: float, t: date | None = None) -> float:
        if self.terminated:
            return self.settlement_value or 0.0
        return self._move(self.value, self.reference_price, S)

    def reset_level(self) -> float:
        return self.reference_price * (1 - self._sign * self.reset_threshold)

    def is_knocked_out(self, low: float, high: float) -> bool:
        """En un factor no hay knock-out: devuelve si el día toca el umbral de reset."""
        lvl = self.reset_level()
        return low <= lvl if self.direction is Direction.LONG else high >= lvl

    def _adverse(self, price: float, level: float) -> bool:
        return price <= level if self.direction is Direction.LONG else price >= level

    def daily_update(self, bar: DailyBar, days_elapsed: int = 1, **kwargs) -> list[Event]:
        if self.terminated:
            return []
        events: list[Event] = []
        cost = self.annual_cost() * days_elapsed / DAYS_PER_YEAR
        old = self.value
        self.value *= (1 - cost)
        events.append(Event(bar.date, "financing",
                            f"Financiación {old:.4f} → {self.value:.4f}", {"cost": cost}))

        # Gap en apertura más allá del umbral: el rebalanceo se hace a la apertura.
        if self._adverse(bar.open, self.reset_level()):
            self.value = self._move(self.value, self.reference_price, bar.open)
            self.reference_price = bar.open
            events.append(Event(bar.date, "reset", f"Reset por gap a {bar.open:.4f}",
                                {"level": bar.open, "value": self.value}))
        extreme = bar.low if self.direction is Direction.LONG else bar.high
        while self.value > 0 and self._adverse(extreme, self.reset_level()):
            lvl = self.reset_level()
            self.value = self._move(self.value, self.reference_price, lvl)
            self.reference_price = lvl
            events.append(Event(bar.date, "reset", f"Reset intradía a {lvl:.4f}",
                                {"level": lvl, "value": self.value}))

        self.value = self._move(self.value, self.reference_price, bar.close)
        self.reference_price = bar.close
        if self.value <= 0:
            self.terminated = True
            self.settlement_value = 0.0
            events.append(Event(bar.date, "knock_out", "Valor 0: certificado liquidado"))
        return events

    def describe(self) -> str:
        d = "Long" if self.direction is Direction.LONG else "Short"
        return f"Factor {d} {self.leverage:g}x (reset {self.reset_threshold:.1%})"
