"""Interfaz común de los productos.

Todos los precios están en la divisa del subyacente y por unidad de producto
(ya multiplicados por el ratio). La conversión a EUR la hace el simulador.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date

from core.config import DEFAULT_BID_ASK_SPREAD
from core.models import DailyBar, Event


class Product(ABC):
    def __init__(self, ratio: float = 1.0, spread_pct: float = DEFAULT_BID_ASK_SPREAD):
        if ratio <= 0:
            raise ValueError("ratio debe ser > 0")
        if not 0 <= spread_pct < 1:
            raise ValueError("spread_pct debe estar en [0, 1)")
        self.ratio = ratio
        self.spread_pct = spread_pct
        self.terminated = False          # knock-out o vencido
        self.settlement_value: float | None = None

    # --- interfaz obligatoria -------------------------------------------
    @abstractmethod
    def price(self, S: float, t: date | None = None) -> float:
        """Valor justo (mid) del producto con el subyacente en S."""

    @abstractmethod
    def is_knocked_out(self, low: float, high: float) -> bool:
        """¿El rango [low, high] del día toca la barrera / umbral?"""

    @abstractmethod
    def daily_update(self, bar: DailyBar, days_elapsed: int = 1, **kwargs) -> list[Event]:
        """Procesa un día: ajustes, comprobación de barrera, liquidación."""

    @abstractmethod
    def describe(self) -> str: ...

    # --- comunes ----------------------------------------------------------
    def bid(self, S: float, t: date | None = None) -> float:
        if self.terminated:
            return self.settlement_value or 0.0
        return self.price(S, t) * (1 - self.spread_pct / 2)

    def ask(self, S: float, t: date | None = None) -> float:
        if self.terminated:
            raise RuntimeError("Producto liquidado: no se puede comprar")
        return self.price(S, t) * (1 + self.spread_pct / 2)
