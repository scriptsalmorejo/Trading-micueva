"""Interfaz de proveedor de datos. Cambiar de fuente = implementar esta clase."""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, timedelta

from core.models import DailyBar


class DataError(RuntimeError):
    pass


class DataProvider(ABC):
    """Velas diarias (OHLC sin ajustar por dividendos, sí por splits), dividendos,
    divisa del ticker y tipo de cambio frente al EUR."""

    @abstractmethod
    def get_history(self, ticker: str, start: date, end: date) -> list[DailyBar]:
        """Velas con start <= fecha <= end, ordenadas. Lista vacía si no hay datos."""

    @abstractmethod
    def get_dividends(self, ticker: str, start: date, end: date) -> dict[date, float]:
        """Dividendo por acción en su fecha ex, en la divisa del ticker."""

    @abstractmethod
    def get_currency(self, ticker: str) -> str:
        """Código ISO de la divisa de cotización (USD, EUR...)."""

    # --- utilidades comunes ---------------------------------------------------
    @staticmethod
    def fx_symbol(currency: str) -> str:
        return f"EUR{currency.upper()}=X"

    def last_bar(self, ticker: str, on: date, lookback_days: int = 10) -> DailyBar:
        bars = self.get_history(ticker, on - timedelta(days=lookback_days), on)
        if not bars:
            raise DataError(f"Sin datos de {ticker} hasta {on}")
        return bars[-1]

    def get_fx_rate(self, currency: str, on: date) -> float:
        """Unidades de `currency` por 1 EUR (p. ej. 1,08 USD por EUR). Último cierre <= on."""
        if currency.upper() == "EUR":
            return 1.0
        return self.last_bar(self.fx_symbol(currency), on).close

    def trading_days(self, ticker: str, start: date, end: date) -> list[date]:
        return [b.date for b in self.get_history(ticker, start, end)]


def clean_bar(d: date, o: float, h: float, l: float, c: float) -> DailyBar:
    """Corrige incoherencias de redondeo típicas de las fuentes gratuitas."""
    o, h, l, c = float(o), float(h), float(l), float(c)
    return DailyBar(d, o, max(h, o, c, l), min(l, o, c, h), c)
