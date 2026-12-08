"""Persistencia SQLite de cuentas, posiciones, operaciones y eventos."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date

from core.models import Event

_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, mode TEXT NOT NULL,   -- live | replay
    initial_balance REAL NOT NULL, cash REAL NOT NULL, commission REAL NOT NULL,
    apply_dividends INTEGER NOT NULL DEFAULT 1,
    current_date TEXT, calendar_ticker TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES accounts(id),
    ticker TEXT NOT NULL, currency TEXT NOT NULL, product_type TEXT NOT NULL,
    description TEXT NOT NULL, product_json TEXT NOT NULL, quantity REAL NOT NULL,
    status TEXT NOT NULL,                     -- open | closed | knocked_out | expired
    open_date TEXT NOT NULL, open_price_eur REAL NOT NULL, open_cost_eur REAL NOT NULL,
    last_update TEXT NOT NULL,
    close_date TEXT, close_price_eur REAL, realized_pnl_eur REAL);
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL, position_id INTEGER NOT NULL,
    date TEXT NOT NULL, side TEXT NOT NULL, quantity REAL NOT NULL, underlying REAL,
    price_ccy REAL NOT NULL, fx REAL NOT NULL, price_eur REAL NOT NULL,
    commission REAL NOT NULL, cash_after REAL NOT NULL);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL, position_id INTEGER,
    date TEXT NOT NULL, kind TEXT NOT NULL, description TEXT NOT NULL, data TEXT);
"""


@dataclass
class Account:
    id: int
    name: str
    mode: str
    initial_balance: float
    cash: float
    commission: float
    apply_dividends: bool
    current_date: date | None
    calendar_ticker: str | None


@dataclass
class PositionRow:
    id: int
    account_id: int
    ticker: str
    currency: str
    product_type: str
    description: str
    product: dict
    quantity: float
    status: str
    open_date: date
    open_price_eur: float
    open_cost_eur: float
    last_update: date
    close_date: date | None
    close_price_eur: float | None
    realized_pnl_eur: float | None


def _d(s):
    return date.fromisoformat(s) if s else None


class Repository:
    def __init__(self, path: str = "paper.db"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)

    # --- cuentas ----------------------------------------------------------------
    def create_account(self, name, mode, initial_balance, commission, apply_dividends=True,
                       current_date=None, calendar_ticker=None, created_at=None) -> int:
        cur = self.conn.execute(
            "INSERT INTO accounts (name, mode, initial_balance, cash, commission, apply_dividends,"
            " current_date, calendar_ticker, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (name, mode, initial_balance, initial_balance, commission, int(apply_dividends),
             current_date.isoformat() if current_date else None, calendar_ticker,
             (created_at or date.today()).isoformat()))
        self.conn.commit()
        return cur.lastrowid

    def get_account(self, account_id: int) -> Account:
        r = self.conn.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
        if r is None:
            raise KeyError(f"Cuenta {account_id} no existe")
        return Account(r["id"], r["name"], r["mode"], r["initial_balance"], r["cash"],
                       r["commission"], bool(r["apply_dividends"]), _d(r["current_date"]),
                       r["calendar_ticker"])

    def list_accounts(self, mode: str | None = None) -> list[Account]:
        q, args = "SELECT id FROM accounts", ()
        if mode:
            q, args = q + " WHERE mode=?", (mode,)
        return [self.get_account(r["id"]) for r in self.conn.execute(q + " ORDER BY id", args)]

    def update_account(self, account_id: int, *, cash: float | None = None,
                       current_date: date | None = None) -> None:
        if cash is not None:
            self.conn.execute("UPDATE accounts SET cash=? WHERE id=?", (cash, account_id))
        if current_date is not None:
            self.conn.execute("UPDATE accounts SET current_date=? WHERE id=?",
                              (current_date.isoformat(), account_id))
        self.conn.commit()

    # --- posiciones ---------------------------------------------------------------
    def insert_position(self, account_id, ticker, currency, product: dict, description,
                        quantity, open_date: date, open_price_eur, open_cost_eur) -> int:
        cur = self.conn.execute(
            "INSERT INTO positions (account_id, ticker, currency, product_type, description,"
            " product_json, quantity, status, open_date, open_price_eur, open_cost_eur,"
            " last_update) VALUES (?,?,?,?,?,?,?,'open',?,?,?,?)",
            (account_id, ticker, currency, product["type"], description, json.dumps(product),
             quantity, open_date.isoformat(), open_price_eur, open_cost_eur,
             open_date.isoformat()))
        self.conn.commit()
        return cur.lastrowid

    def _pos(self, r) -> PositionRow:
        return PositionRow(r["id"], r["account_id"], r["ticker"], r["currency"],
                           r["product_type"], r["description"], json.loads(r["product_json"]),
                           r["quantity"], r["status"], _d(r["open_date"]), r["open_price_eur"],
                           r["open_cost_eur"], _d(r["last_update"]), _d(r["close_date"]),
                           r["close_price_eur"], r["realized_pnl_eur"])

    def get_position(self, position_id: int) -> PositionRow:
        r = self.conn.execute("SELECT * FROM positions WHERE id=?", (position_id,)).fetchone()
        if r is None:
            raise KeyError(f"Posición {position_id} no existe")
        return self._pos(r)

    def list_positions(self, account_id: int, status: str | None = None) -> list[PositionRow]:
        q, args = "SELECT * FROM positions WHERE account_id=?", [account_id]
        if status:
            q += " AND status=?"
            args.append(status)
        return [self._pos(r) for r in self.conn.execute(q + " ORDER BY id", args)]

    def update_position_state(self, position_id: int, product: dict, last_update: date,
                              description: str) -> None:
        self.conn.execute("UPDATE positions SET product_json=?, last_update=?, description=?"
                          " WHERE id=?", (json.dumps(product), last_update.isoformat(),
                                          description, position_id))
        self.conn.commit()

    def close_position(self, position_id: int, status: str, close_date: date,
                       close_price_eur: float, realized_pnl_eur: float) -> None:
        self.conn.execute("UPDATE positions SET status=?, close_date=?, close_price_eur=?,"
                          " realized_pnl_eur=? WHERE id=?",
                          (status, close_date.isoformat(), close_price_eur, realized_pnl_eur,
                           position_id))
        self.conn.commit()

    # --- operaciones y eventos ------------------------------------------------------
    def insert_trade(self, account_id, position_id, d: date, side, quantity, underlying,
                     price_ccy, fx, price_eur, commission, cash_after) -> None:
        self.conn.execute(
            "INSERT INTO trades (account_id, position_id, date, side, quantity, underlying,"
            " price_ccy, fx, price_eur, commission, cash_after) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (account_id, position_id, d.isoformat(), side, quantity, underlying, price_ccy,
             fx, price_eur, commission, cash_after))
        self.conn.commit()

    def list_trades(self, account_id: int) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT * FROM trades WHERE account_id=? ORDER BY date, id", (account_id,))]

    def insert_event(self, account_id: int, position_id: int | None, ev: Event) -> None:
        self.conn.execute(
            "INSERT INTO events (account_id, position_id, date, kind, description, data)"
            " VALUES (?,?,?,?,?,?)", (account_id, position_id, ev.date.isoformat(), ev.kind,
                                      ev.description, json.dumps(ev.data)))
        self.conn.commit()

    def list_events(self, account_id: int, kinds: tuple[str, ...] | None = None) -> list[dict]:
        rows = [dict(r) for r in self.conn.execute(
            "SELECT * FROM events WHERE account_id=? ORDER BY date, id", (account_id,))]
        return [r for r in rows if not kinds or r["kind"] in kinds]
