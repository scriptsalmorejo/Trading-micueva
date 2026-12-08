"""Modo replay: una cuenta con reloj propio que avanza día a día sobre datos históricos.

Sin look-ahead: el simulador solo pide velas hasta la fecha actual de la cuenta.
El calendario de sesiones sale del ticker de referencia (`calendar_ticker`).
"""
from __future__ import annotations

from datetime import date, timedelta

from core.config import COMMISSION_EUR, INITIAL_BALANCE_EUR
from core.models import Event
from portfolio.simulator import PortfolioSimulator


class ReplayController:
    def __init__(self, sim: PortfolioSimulator):
        self.sim = sim

    def start(self, name: str, start_date: date, calendar_ticker: str,
              initial_balance: float = INITIAL_BALANCE_EUR,
              commission: float = COMMISSION_EUR, apply_dividends: bool = True) -> int:
        today = self.sim.clock()
        if start_date >= today:
            raise ValueError("La fecha de inicio del replay debe estar en el pasado")
        # precarga (la caché guarda todo el rango) y ajusta a la última sesión <= inicio
        self.sim.provider.get_history(calendar_ticker, start_date - timedelta(days=400), today)
        first = self.sim.provider.last_bar(calendar_ticker, start_date).date
        return self.sim.create_account(name, initial_balance, commission, "replay", first,
                                       calendar_ticker, apply_dividends)

    def current_date(self, account_id: int) -> date:
        return self.sim.repo.get_account(account_id).current_date

    def next_trading_day(self, account_id: int) -> date | None:
        acc = self.sim.repo.get_account(account_id)
        limit = self.sim.clock() - timedelta(days=1)        # solo días ya cerrados
        if acc.current_date >= limit:
            return None
        bars = self.sim.provider.get_history(acc.calendar_ticker,
                                             acc.current_date + timedelta(days=1),
                                             min(acc.current_date + timedelta(days=15), limit))
        return bars[0].date if bars else None

    def advance(self, account_id: int, days: int = 1) -> list[Event]:
        """Avanza `days` sesiones, procesando cada una. Devuelve los eventos generados."""
        events: list[Event] = []
        for _ in range(days):
            nd = self.next_trading_day(account_id)
            if nd is None:
                break
            self.sim.repo.update_account(account_id, current_date=nd)
            events += self.sim.run_daily(account_id, nd)
        return events
