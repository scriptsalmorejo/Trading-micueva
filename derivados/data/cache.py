"""Caché SQLite delante de cualquier DataProvider.

Guarda velas, dividendos y divisa. Por ticker registra el rango ya descargado y solo
vuelve a pedir datos fuera de él. El día de hoy nunca se da por cerrado.
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from core.models import DailyBar
from data.provider import DataProvider

_SCHEMA = """
CREATE TABLE IF NOT EXISTS bars (ticker TEXT, date TEXT, open REAL, high REAL, low REAL,
    close REAL, PRIMARY KEY (ticker, date));
CREATE TABLE IF NOT EXISTS dividends (ticker TEXT, date TEXT, amount REAL,
    PRIMARY KEY (ticker, date));
CREATE TABLE IF NOT EXISTS coverage (ticker TEXT PRIMARY KEY, start TEXT, end TEXT);
CREATE TABLE IF NOT EXISTS meta (ticker TEXT PRIMARY KEY, currency TEXT);
"""


class CachedProvider(DataProvider):
    def __init__(self, inner: DataProvider, db_path: str = "cache.db",
                 today: date | None = None):
        self.inner = inner
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.executescript(_SCHEMA)
        self._today = today

    @property
    def today(self) -> date:
        return self._today or date.today()

    def _ensure(self, ticker: str, start: date, end: date) -> None:
        row = self.conn.execute("SELECT start, end FROM coverage WHERE ticker=?",
                                (ticker,)).fetchone()
        if row:
            c_start, c_end = date.fromisoformat(row[0]), date.fromisoformat(row[1])
            if start >= c_start and end <= c_end:
                return
            # pedir solo los tramos que faltan
            ranges = []
            if start < c_start:
                ranges.append((start, c_start - timedelta(days=1)))
            if end > c_end:
                ranges.append((c_end + timedelta(days=1), end))
            new_start, new_end = min(start, c_start), max(end, c_end)
        else:
            ranges, new_start, new_end = [(start, end)], start, end
        for a, b in ranges:
            bars = self.inner.get_history(ticker, a, b)
            self.conn.executemany(
                "INSERT OR REPLACE INTO bars VALUES (?,?,?,?,?,?)",
                [(ticker, x.date.isoformat(), x.open, x.high, x.low, x.close) for x in bars])
            if not ticker.endswith("=X"):
                divs = self.inner.get_dividends(ticker, a, b)
                self.conn.executemany("INSERT OR REPLACE INTO dividends VALUES (?,?,?)",
                                      [(ticker, d.isoformat(), v) for d, v in divs.items()])
        closed_end = min(new_end, self.today - timedelta(days=1))
        if closed_end >= new_start:
            self.conn.execute("INSERT OR REPLACE INTO coverage VALUES (?,?,?)",
                              (ticker, new_start.isoformat(), closed_end.isoformat()))
        self.conn.commit()

    def get_history(self, ticker, start, end):
        self._ensure(ticker, start, end)
        rows = self.conn.execute(
            "SELECT date, open, high, low, close FROM bars WHERE ticker=? AND date BETWEEN ? AND ?"
            " ORDER BY date", (ticker, start.isoformat(), end.isoformat())).fetchall()
        return [DailyBar(date.fromisoformat(r[0]), *r[1:]) for r in rows]

    def get_dividends(self, ticker, start, end):
        self._ensure(ticker, start, end)
        rows = self.conn.execute(
            "SELECT date, amount FROM dividends WHERE ticker=? AND date BETWEEN ? AND ?",
            (ticker, start.isoformat(), end.isoformat())).fetchall()
        return {date.fromisoformat(d): a for d, a in rows}

    def get_currency(self, ticker):
        row = self.conn.execute("SELECT currency FROM meta WHERE ticker=?", (ticker,)).fetchone()
        if row:
            return row[0]
        cur = self.inner.get_currency(ticker)
        self.conn.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (ticker, cur))
        self.conn.commit()
        return cur
