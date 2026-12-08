"""Simulador de cartera (paper trading) para knock-outs, factores y warrants.

Reglas:
- Se compra al ask y se vende al bid del producto, con el subyacente al último cierre
  disponible (datos diarios). Precio en EUR = precio en divisa / (divisa por EUR).
- Comisión fija por operación (1 € por defecto). Los knock-outs y vencimientos se
  liquidan solos, sin comisión.
- Proceso diario: para cada posición abierta, recorre las velas desde la última
  actualización: financiación (días naturales), dividendos (opcional, solo knock-out),
  barrera con máximo/mínimo y liquidación.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable

from core.config import COMMISSION_EUR, INITIAL_BALANCE_EUR
from core.models import DailyBar, Event
from data.provider import DataProvider
from portfolio.db import Account, PositionRow, Repository
from products.base import Product
from products.factor import FactorCertificate
from products.knockout import KnockOut
from products.serialization import from_dict, to_dict


class TradingError(RuntimeError):
    pass


@dataclass
class Quote:
    date: date
    underlying: float
    currency: str
    fx: float               # unidades de divisa por EUR
    mid_ccy: float
    bid_ccy: float
    ask_ccy: float

    @property
    def bid_eur(self) -> float:
        return self.bid_ccy / self.fx

    @property
    def ask_eur(self) -> float:
        return self.ask_ccy / self.fx


@dataclass
class PositionValuation:
    position: PositionRow
    quote: Quote
    value_eur: float          # cantidad × bid en EUR
    unrealized_eur: float     # neto: incluye la comisión de compra y la de una venta ahora
    leverage: float | None


@dataclass
class AccountSnapshot:
    date: date
    cash: float
    positions_value: float
    equity: float
    realized_pnl: float
    unrealized_pnl: float
    initial_balance: float
    positions: list[PositionValuation] = field(default_factory=list)

    @property
    def total_return(self) -> float:
        return self.equity / self.initial_balance - 1


class PortfolioSimulator:
    def __init__(self, repo: Repository, provider: DataProvider,
                 clock: Callable[[], date] = date.today):
        self.repo = repo
        self.provider = provider
        self.clock = clock

    # --- cuentas ----------------------------------------------------------------
    def create_account(self, name: str, initial_balance: float = INITIAL_BALANCE_EUR,
                       commission: float = COMMISSION_EUR, mode: str = "live",
                       start_date: date | None = None, calendar_ticker: str | None = None,
                       apply_dividends: bool = True) -> int:
        if initial_balance <= 0 or commission < 0:
            raise ValueError("saldo > 0 y comisión >= 0")
        if mode not in ("live", "replay"):
            raise ValueError("mode: live | replay")
        if mode == "replay" and start_date is None:
            raise ValueError("Una cuenta replay necesita fecha de inicio")
        return self.repo.create_account(name, mode, initial_balance, commission,
                                        apply_dividends, start_date, calendar_ticker,
                                        created_at=self.clock())

    def account_date(self, account: Account) -> date:
        return account.current_date if account.mode == "replay" else self.clock()

    # --- precios ------------------------------------------------------------------
    def quote(self, ticker: str, product: Product, on: date) -> Quote:
        bar = self.provider.last_bar(ticker, on)
        cur = self.provider.get_currency(ticker)
        fx = self.provider.get_fx_rate(cur, bar.date)
        S = bar.close
        mid = product.price(S, bar.date)
        ask = product.ask(S, bar.date) if not product.terminated else mid
        return Quote(bar.date, S, cur, fx, mid, product.bid(S, bar.date), ask)

    # --- operar -------------------------------------------------------------------
    def open_position(self, account_id: int, ticker: str, product: Product,
                      quantity: int, on: date | None = None) -> int:
        acc = self.repo.get_account(account_id)
        on = on or self.account_date(acc)
        if quantity <= 0 or int(quantity) != quantity:
            raise TradingError("La cantidad debe ser un entero positivo")
        if product.terminated:
            raise TradingError("El producto ya está liquidado")
        bar = self.provider.last_bar(ticker, on)
        if isinstance(product, FactorCertificate):
            product.reference_price = bar.close        # el factor arranca al precio actual
        if isinstance(product, KnockOut) and product.is_knocked_out(bar.close, bar.close):
            raise TradingError("El subyacente ya está más allá de la barrera")
        q = self.quote(ticker, product, on)
        if q.ask_ccy <= 0:
            raise TradingError("El producto no tiene valor (fuera de dinero)")
        cost = quantity * q.ask_eur + acc.commission
        if cost > acc.cash + 1e-9:
            raise TradingError(f"Saldo insuficiente: necesitas {cost:.2f} €, tienes {acc.cash:.2f} €")
        pos_id = self.repo.insert_position(account_id, ticker, q.currency, to_dict(product),
                                           product.describe(), quantity, q.date, q.ask_eur, cost)
        cash = acc.cash - cost
        self.repo.update_account(account_id, cash=cash)
        self.repo.insert_trade(account_id, pos_id, q.date, "buy", quantity, q.underlying,
                               q.ask_ccy, q.fx, q.ask_eur, acc.commission, cash)
        self.repo.insert_event(account_id, pos_id, Event(
            q.date, "open", f"Compra {quantity} × {product.describe()} a {q.ask_eur:.4f} €",
            {"cost_eur": cost}))
        return pos_id

    def close_position(self, position_id: int, on: date | None = None) -> float:
        """Vende al bid. Antes procesa los días pendientes (puede haber knock-out)."""
        pos = self.repo.get_position(position_id)
        acc = self.repo.get_account(pos.account_id)
        on = on or self.account_date(acc)
        if pos.status != "open":
            raise TradingError(f"La posición ya está cerrada ({pos.status})")
        self._update_position(acc, pos, on)
        pos = self.repo.get_position(position_id)
        if pos.status != "open":
            raise TradingError(f"La posición se liquidó antes de cerrar ({pos.status})")
        product = from_dict(pos.product)
        q = self.quote(pos.ticker, product, on)
        acc = self.repo.get_account(pos.account_id)
        proceeds = pos.quantity * q.bid_eur - acc.commission
        pnl = proceeds - pos.open_cost_eur
        cash = acc.cash + proceeds
        self.repo.update_account(acc.id, cash=cash)
        self.repo.insert_trade(acc.id, pos.id, q.date, "sell", pos.quantity, q.underlying,
                               q.bid_ccy, q.fx, q.bid_eur, acc.commission, cash)
        self.repo.close_position(pos.id, "closed", q.date, q.bid_eur, pnl)
        self.repo.insert_event(acc.id, pos.id, Event(
            q.date, "close", f"Venta a {q.bid_eur:.4f} €; P&L {pnl:+.2f} €", {"pnl_eur": pnl}))
        return pnl

    # --- proceso diario ---------------------------------------------------------------
    def run_daily(self, account_id: int, on: date | None = None) -> list[Event]:
        acc = self.repo.get_account(account_id)
        on = on or self.account_date(acc)
        events: list[Event] = []
        for pos in self.repo.list_positions(account_id, "open"):
            events += self._update_position(self.repo.get_account(account_id), pos, on)
        return events

    def _update_position(self, acc: Account, pos: PositionRow, on: date) -> list[Event]:
        start = pos.last_update + timedelta(days=1)
        if start > on:
            return []
        product = from_dict(pos.product)
        bars: list[DailyBar] = self.provider.get_history(pos.ticker, start, on)
        divs = (self.provider.get_dividends(pos.ticker, start, on)
                if acc.apply_dividends and isinstance(product, KnockOut) else {})
        events: list[Event] = []
        last = pos.last_update
        for bar in bars:
            evs = product.daily_update(bar, (bar.date - last).days,
                                       dividend=divs.get(bar.date, 0.0))
            last = bar.date
            for ev in evs:
                self.repo.insert_event(acc.id, pos.id, ev)
            events += evs
            if product.terminated:
                self._settle(acc, pos, product, bar.date)
                break
        self.repo.update_position_state(pos.id, to_dict(product), last, product.describe())
        return events

    def _settle(self, acc: Account, pos: PositionRow, product: Product, d: date) -> None:
        fx = self.provider.get_fx_rate(pos.currency, d)
        price_eur = (product.settlement_value or 0.0) / fx
        proceeds = pos.quantity * price_eur
        pnl = proceeds - pos.open_cost_eur
        cash = self.repo.get_account(acc.id).cash + proceeds
        self.repo.update_account(acc.id, cash=cash)
        status = "expired" if pos.product_type == "warrant" else "knocked_out"
        self.repo.insert_trade(acc.id, pos.id, d, "settle", pos.quantity, None,
                               product.settlement_value or 0.0, fx, price_eur, 0.0, cash)
        self.repo.close_position(pos.id, status, d, price_eur, pnl)

    # --- valoración ---------------------------------------------------------------
    def snapshot(self, account_id: int, on: date | None = None) -> AccountSnapshot:
        """Foto de la cuenta (no procesa días: llama antes a run_daily)."""
        acc = self.repo.get_account(account_id)
        on = on or self.account_date(acc)
        vals: list[PositionValuation] = []
        for pos in self.repo.list_positions(account_id, "open"):
            product = from_dict(pos.product)
            q = self.quote(pos.ticker, product, on)
            value = pos.quantity * q.bid_eur
            lev = product.leverage(q.underlying) if isinstance(product, KnockOut) else (
                product.leverage if isinstance(product, FactorCertificate) else None)
            vals.append(PositionValuation(pos, q, value,
                                          value - acc.commission - pos.open_cost_eur, lev))
        realized = sum(p.realized_pnl_eur or 0.0
                       for p in self.repo.list_positions(account_id) if p.status != "open")
        pv = sum(v.value_eur for v in vals)
        return AccountSnapshot(on, acc.cash, pv, acc.cash + pv, realized,
                               sum(v.unrealized_eur for v in vals), acc.initial_balance, vals)
