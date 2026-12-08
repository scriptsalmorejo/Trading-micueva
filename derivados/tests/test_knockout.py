from datetime import date

import pytest

from core.config import FinancingConfig
from core.models import DailyBar, Direction
from products.knockout import KnockOut

D = date(2026, 1, 5)


def bar(o, h, l, c, d=D):
    return DailyBar(d, o, h, l, c)


# --- valor -------------------------------------------------------------------
def test_long_value():
    ko = KnockOut(Direction.LONG, strike=100, ratio=0.1)
    assert ko.price(120) == pytest.approx(2.0)
    assert ko.price(90) == 0.0


def test_short_value():
    ko = KnockOut(Direction.SHORT, strike=100, ratio=0.1)
    assert ko.price(80) == pytest.approx(2.0)
    assert ko.price(110) == 0.0


def test_leverage_and_distance():
    ko = KnockOut(Direction.LONG, strike=100, ratio=0.1)
    assert ko.leverage(120) == pytest.approx(6.0)        # 120×0,1 / 2
    assert ko.distance_to_barrier(120) == pytest.approx(20 / 120)


def test_bid_ask_spread():
    ko = KnockOut(Direction.LONG, strike=100, ratio=0.1, spread_pct=0.005)
    assert ko.ask(120) == pytest.approx(2.0 * 1.0025)
    assert ko.bid(120) == pytest.approx(2.0 * 0.9975)
    assert (ko.ask(120) - ko.bid(120)) / ko.price(120) == pytest.approx(0.005)


def test_barrier_buffer():
    long_ = KnockOut(Direction.LONG, strike=100, barrier_buffer_pct=0.02)
    short = KnockOut(Direction.SHORT, strike=100, barrier_buffer_pct=0.02)
    assert long_.barrier == pytest.approx(102)
    assert short.barrier == pytest.approx(98)


# --- ajuste diario del strike -----------------------------------------------
def test_long_strike_adjust_one_day():
    ko = KnockOut(Direction.LONG, strike=100)
    ko.adjust_strike(1)
    assert ko.strike == pytest.approx(100 * (1 + 0.065 / 365))


def test_long_strike_adjust_weekend():
    ko = KnockOut(Direction.LONG, strike=100)
    ko.daily_update(bar(150, 151, 149, 150), days_elapsed=3)   # viernes → lunes
    assert ko.strike == pytest.approx(100 * (1 + 0.065 / 365) ** 3)


def test_short_strike_rises_when_base_above_spread():
    ko = KnockOut(Direction.SHORT, strike=100)                 # 4 % − 2,5 % = +1,5 %
    ko.adjust_strike(1)
    assert ko.strike == pytest.approx(100 * (1 + 0.015 / 365))
    assert ko.strike > 100


def test_short_strike_falls_when_spread_above_base():
    ko = KnockOut(Direction.SHORT, strike=100,
                  financing=FinancingConfig(base_rate=0.01, issuer_spread=0.025))
    ko.adjust_strike(1)
    assert ko.strike == pytest.approx(100 * (1 - 0.015 / 365))


def test_strike_adjust_one_year_magnitude():
    ko = KnockOut(Direction.LONG, strike=100)
    ko.adjust_strike(365)
    assert ko.strike == pytest.approx(106.71, abs=0.01)        # ≈ e^0,065


def test_dividend_lowers_strike():
    ko = KnockOut(Direction.LONG, strike=100, financing=FinancingConfig(0, 0))
    ko.daily_update(bar(150, 151, 149, 150), dividend=2.0)
    assert ko.strike == pytest.approx(98.0)


def test_barrier_follows_strike():
    ko = KnockOut(Direction.LONG, strike=100, barrier_buffer_pct=0.02)
    ko.adjust_strike(30)
    assert ko.barrier == pytest.approx(ko.strike * 1.02)


# --- knock-out con high/low -------------------------------------------------
def test_long_ko_uses_low_not_close():
    ko = KnockOut(Direction.LONG, strike=100, financing=FinancingConfig(0, 0))
    events = ko.daily_update(bar(105, 106, 99.5, 105))         # cierre muy por encima
    assert ko.terminated
    assert any(e.kind == "knock_out" for e in events)
    assert ko.price(105) == 0.0                                 # sin buffer: residual 0


def test_long_no_ko_if_low_above_barrier():
    ko = KnockOut(Direction.LONG, strike=100, financing=FinancingConfig(0, 0))
    ko.daily_update(bar(105, 106, 100.5, 101))
    assert not ko.terminated


def test_short_ko_uses_high_not_close():
    ko = KnockOut(Direction.SHORT, strike=100, financing=FinancingConfig(0, 0))
    ko.daily_update(bar(95, 100.2, 94, 95))
    assert ko.terminated


def test_short_no_ko_if_high_below_barrier():
    ko = KnockOut(Direction.SHORT, strike=100, financing=FinancingConfig(0, 0))
    ko.daily_update(bar(95, 99.9, 94, 95))
    assert not ko.terminated


def test_ko_checked_after_financing():
    """El strike sube antes de comprobar: un mínimo justo encima del strike viejo hace KO."""
    ko = KnockOut(Direction.LONG, strike=100)
    new_strike = 100 * (1 + 0.065 / 365)
    ko.daily_update(bar(105, 106, (100 + new_strike) / 2, 105))
    assert ko.terminated


def test_residual_value_with_buffer():
    ko = KnockOut(Direction.LONG, strike=100, ratio=0.1, barrier_buffer_pct=0.02,
                  financing=FinancingConfig(0, 0))
    ko.daily_update(bar(105, 106, 101, 103))
    assert ko.terminated
    assert ko.settlement_value == pytest.approx((102 - 100) * 0.1)
    assert ko.bid(103) == pytest.approx(0.2)


def test_residual_value_gap_down_uses_open():
    ko = KnockOut(Direction.LONG, strike=100, ratio=0.1, barrier_buffer_pct=0.02,
                  financing=FinancingConfig(0, 0))
    ko.daily_update(bar(101, 101.5, 99, 100))                  # abre por debajo de 102
    assert ko.settlement_value == pytest.approx((101 - 100) * 0.1)


def test_no_updates_after_ko():
    ko = KnockOut(Direction.LONG, strike=100)
    ko.daily_update(bar(105, 106, 99, 105))
    strike = ko.strike
    assert ko.daily_update(bar(105, 106, 104, 105)) == []
    assert ko.strike == strike
    with pytest.raises(RuntimeError):
        ko.ask(105)
