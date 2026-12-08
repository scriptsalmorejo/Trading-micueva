"""Proveedor en memoria para tests y demos sin conexión."""
from __future__ import annotations

import math
import random
from datetime import date, timedelta

from core.models import DailyBar
from data.provider import DataProvider, clean_bar


class FakeProvider(DataProvider):
    def __init__(self, bars: dict[str, list[DailyBar]] | None = None,
                 currencies: dict[str, str] | None = None,
                 dividends: dict[str, dict[date, float]] | None = None):
        self.bars = {k: sorted(v, key=lambda b: b.date) for k, v in (bars or {}).items()}
        self.currencies = currencies or {}
        self.dividends = dividends or {}
        self.calls: list[tuple] = []      # para comprobar la caché en tests

    def get_history(self, ticker, start, end):
        self.calls.append(("history", ticker, start, end))
        return [b for b in self.bars.get(ticker, []) if start <= b.date <= end]

    def get_dividends(self, ticker, start, end):
        return {d: v for d, v in self.dividends.get(ticker, {}).items() if start <= d <= end}

    def get_currency(self, ticker):
        return self.currencies.get(ticker, "USD")


def business_days(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def bars_from_closes(closes: list[float], start: date, wick: float = 0.0) -> list[DailyBar]:
    """Velas de días laborables: open = cierre previo, mechas de ±wick (fracción)."""
    out, prev = [], closes[0]
    for d, c in zip(business_days(start, len(closes)), closes):
        o = prev
        out.append(clean_bar(d, o, max(o, c) * (1 + wick), min(o, c) * (1 - wick), c))
        prev = c
    return out


def synthetic_bars(n: int, start: date, s0: float = 100.0, vol: float = 0.25,
                   drift: float = 0.0, seed: int = 1) -> list[DailyBar]:
    """Paseo log-normal con mechas aleatorias (solo para probar el código)."""
    rng = random.Random(seed)
    sd = vol / math.sqrt(252)
    out, prev = [], s0
    for d in business_days(start, n):
        c = prev * math.exp(rng.gauss(drift / 252 - sd * sd / 2, sd))
        h = max(prev, c) * (1 + abs(rng.gauss(0, sd / 2)))
        l = min(prev, c) * (1 - abs(rng.gauss(0, sd / 2)))
        out.append(clean_bar(d, prev, h, l, c))
        prev = c
    return out
