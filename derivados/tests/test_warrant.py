"""Black-Scholes frente a ejemplos de Hull, 'Options, Futures and Other Derivatives'."""
import math
from datetime import date, timedelta

import pytest

from core.models import DailyBar, OptionType
from products.warrant import Warrant, bs_greeks, bs_price

C, P = OptionType.CALL, OptionType.PUT


def test_hull_example_call_put():
    # S=42, K=40, r=10 %, σ=20 %, T=0,5 → call 4,76; put 0,81
    assert bs_price(42, 40, 0.5, 0.10, 0.20, C) == pytest.approx(4.76, abs=0.005)
    assert bs_price(42, 40, 0.5, 0.10, 0.20, P) == pytest.approx(0.81, abs=0.005)


def test_hull_greeks_example():
    # S=49, K=50, r=5 %, σ=20 %, T=20 semanas: call 2,40; Δ 0,522; Γ 0,066;
    # vega 12,1 (por 1,00 de σ); theta −4,31 al año; rho 8,91
    T = 20 / 52
    assert bs_price(49, 50, T, 0.05, 0.20, C) == pytest.approx(2.40, abs=0.005)
    g = bs_greeks(49, 50, T, 0.05, 0.20, C)
    assert g.delta == pytest.approx(0.522, abs=0.001)
    assert g.gamma == pytest.approx(0.066, abs=0.001)
    assert g.vega_pt * 100 == pytest.approx(12.1, abs=0.05)
    assert g.theta_day * 365 == pytest.approx(-4.31, abs=0.01)
    assert g.rho_pt * 100 == pytest.approx(8.91, abs=0.01)


@pytest.mark.parametrize("S,K,T,r,s,q", [(100, 100, 1, 0.04, 0.3, 0.0),
                                         (80, 100, 0.25, 0.02, 0.5, 0.01),
                                         (150, 120, 2, 0.05, 0.15, 0.02)])
def test_put_call_parity(S, K, T, r, s, q):
    c, p = bs_price(S, K, T, r, s, C, q), bs_price(S, K, T, r, s, P, q)
    assert c - p == pytest.approx(S * math.exp(-q * T) - K * math.exp(-r * T))


def test_delta_put_call_relation():
    gc, gp = bs_greeks(100, 100, 0.5, 0.03, 0.25, C), bs_greeks(100, 100, 0.5, 0.03, 0.25, P)
    assert gc.delta - gp.delta == pytest.approx(1.0)
    assert gc.gamma == pytest.approx(gp.gamma)


def test_expired_is_intrinsic():
    assert bs_price(110, 100, 0, 0.04, 0.3, C) == 10
    assert bs_price(110, 100, 0, 0.04, 0.3, P) == 0


def test_warrant_class_ratio_and_expiry():
    t0 = date(2026, 1, 1)
    w = Warrant(C, 40, t0 + timedelta(days=183), 0.2, ratio=0.1, rate=0.10)
    T = 183 / 365
    assert w.price(42, t0) == pytest.approx(0.1 * bs_price(42, 40, T, 0.10, 0.2, C))
    assert w.greeks(42, t0).delta == pytest.approx(0.1 * bs_greeks(42, 40, T, 0.10, 0.2, C).delta)
    assert w.price(42, t0) < w.ask(42, t0)
    ev = w.daily_update(DailyBar(w.expiry, 44, 45, 43, 44))
    assert ev and ev[0].kind == "expiry"
    assert w.terminated and w.settlement_value == pytest.approx(0.4)
    assert not w.is_knocked_out(0, 1e9)
