"""Valores por defecto de la app. Todo es configurable desde la UI."""
from dataclasses import dataclass

DAYS_PER_YEAR = 365          # convención para financiación (días naturales)
TRADING_DAYS_PER_YEAR = 252  # convención para volatilidad realizada

DEFAULT_BID_ASK_SPREAD = 0.005   # 0,5 % del valor del producto (bid-ask total)
COMMISSION_EUR = 1.0             # comisión fija por operación (Trade Republic)
INITIAL_BALANCE_EUR = 1000.0


@dataclass(frozen=True)
class FinancingConfig:
    """Financiación del emisor.

    Knock-out Long: el strike sube cada día (base + spread)/365.
    Knock-out Short: el strike cambia (base − spread)/365; con base > spread SUBE
    (favorable al tenedor), con base < spread baja.
    """
    base_rate: float = 0.04
    issuer_spread: float = 0.025

    def long_daily_rate(self) -> float:
        return (self.base_rate + self.issuer_spread) / DAYS_PER_YEAR

    def short_daily_rate(self) -> float:
        return (self.base_rate - self.issuer_spread) / DAYS_PER_YEAR
