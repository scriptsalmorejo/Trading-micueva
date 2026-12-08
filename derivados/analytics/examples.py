"""Ejemplos numéricos para la pestaña Aprende (calculados con los mismos motores)."""
from __future__ import annotations

from datetime import date, timedelta

from core.config import FinancingConfig
from core.models import DailyBar, Direction, OptionType
from products.factor import FactorCertificate
from products.knockout import KnockOut
from products.warrant import Warrant


def knockout_example() -> dict:
    ko = KnockOut(Direction.LONG, strike=90, ratio=0.1)
    out = {"S": 100.0, "strike": 90.0, "ratio": 0.1, "price": ko.price(100),
           "leverage": ko.leverage(100), "price_up": ko.price(105), "price_down": ko.price(95)}
    out["ret_up"] = out["price_up"] / out["price"] - 1
    out["ret_down"] = out["price_down"] / out["price"] - 1
    ko.adjust_strike(30)
    out["strike_30d"] = ko.strike
    out["price_30d_flat"] = ko.price(100)
    return out


def factor_example(leverage: int = 5, move: float = 0.03, days: int = 10) -> dict:
    """Subyacente alterna +move/−move: acaba ligeramente abajo; el factor, bastante más."""
    cert = FactorCertificate(Direction.LONG, leverage, 100, initial_value=10,
                             financing=FinancingConfig(0, 0), fee=0)
    S, path_u, path_f = 100.0, [100.0], [10.0]
    d = date(2026, 1, 1)
    for i in range(days):
        new = S * (1 + move if i % 2 == 0 else 1 - move)
        d += timedelta(days=1)
        cert.daily_update(DailyBar(d, S, max(S, new), min(S, new), new))
        S = new
        path_u.append(S)
        path_f.append(cert.value)
    return {"leverage": leverage, "move": move, "days": days, "underlying": path_u,
            "factor": path_f, "ret_underlying": S / 100 - 1, "ret_factor": cert.value / 10 - 1,
            "naive": leverage * (S / 100 - 1)}


def warrant_example() -> dict:
    t0 = date(2026, 1, 1)
    w = Warrant(OptionType.CALL, 100, t0 + timedelta(days=182), 0.30, ratio=0.1, rate=0.04)
    g = w.greeks(100, t0)
    return {"S": 100.0, "strike": 100.0, "vol": 0.30, "days": 182, "ratio": 0.1,
            "price": w.price(100, t0), "delta": g.delta, "theta": g.theta_day, "vega": g.vega_pt,
            "price_up": w.price(105, t0), "price_30d_later": w.price(100, t0 + timedelta(30))}
