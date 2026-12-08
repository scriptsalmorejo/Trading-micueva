from datetime import date, timedelta

import pytest

from core.config import FinancingConfig
from core.models import DailyBar, Direction
from products.factor import FactorCertificate

NO_COST = FinancingConfig(0.0, 0.0)
D0 = date(2026, 1, 5)


def run(cert, closes):
    """Velas sin mechas: open = cierre previo, high/low = extremos de open y close."""
    prev = cert.reference_price
    for i, c in enumerate(closes):
        cert.daily_update(DailyBar(D0 + timedelta(i), prev, max(prev, c), min(prev, c), c))
        prev = c
    return cert


def test_volatility_decay_2x():
    cert = FactorCertificate(Direction.LONG, 2, 100, initial_value=10,
                             reset_threshold=0.45, financing=NO_COST, fee=0)
    run(cert, [110, 99])                       # subyacente −1 %
    assert cert.value == pytest.approx(10 * 1.2 * 0.8)          # 9,60 → −4 %
    assert cert.value < 10 * (1 + 2 * (99 / 100 - 1))           # peor que 2 × (−1 %)


def test_decay_matches_manual_path():
    closes = [102, 97, 104, 99, 101, 95, 100]
    L = 3
    cert = FactorCertificate(Direction.LONG, L, 100, initial_value=10,
                             reset_threshold=0.3, financing=NO_COST, fee=0)
    run(cert, closes)
    manual, prev = 10.0, 100.0
    for c in closes:
        manual *= 1 + L * (c / prev - 1)
        prev = c
    assert cert.value == pytest.approx(manual)
    assert cert.value < 10      # subyacente acaba igual (100) pero el factor pierde


def test_short_decay():
    cert = FactorCertificate(Direction.SHORT, 2, 100, initial_value=10,
                             reset_threshold=0.45, financing=NO_COST, fee=0)
    run(cert, [110, 99])
    assert cert.value == pytest.approx(10 * 0.8 * (1 + 2 * 0.1))   # 9,60


def test_trending_market_beats_simple_leverage():
    """En tendencia sin volatilidad el efecto compuesto favorece al factor."""
    cert = FactorCertificate(Direction.LONG, 2, 100, initial_value=10,
                             reset_threshold=0.45, financing=NO_COST, fee=0)
    run(cert, [105, 110.25])
    assert cert.value == pytest.approx(10 * 1.1 * 1.1)
    assert cert.value > 10 * (1 + 2 * 0.1025)


def test_financing_cost_long():
    cert = FactorCertificate(Direction.LONG, 5, 100, initial_value=10, fee=0.01)
    expected_annual = 4 * (0.04 + 0.025) + 0.01
    assert cert.annual_cost() == pytest.approx(expected_annual)
    run(cert, [100])
    assert cert.value == pytest.approx(10 * (1 - expected_annual / 365))


def test_financing_short_sign():
    cert = FactorCertificate(Direction.SHORT, 5, 100, fee=0.01)
    # gana 6 × 4 % y paga 5 × 2,5 % + 1 % → carry +10,5 %
    assert cert.annual_cost() == pytest.approx(-(6 * 0.04 - 5 * 0.025 - 0.01))


def test_intraday_reset_long():
    cert = FactorCertificate(Direction.LONG, 5, 100, initial_value=10,
                             reset_threshold=0.10, financing=NO_COST, fee=0)
    events = cert.daily_update(DailyBar(D0, 100, 101, 85, 95))
    resets = [e for e in events if e.kind == "reset"]
    assert len(resets) == 1
    # Reset a 90: 10 × (1 − 5×0,10) = 5; después de 90 a 95: 5 × (1 + 5 × 5/90)
    assert cert.value == pytest.approx(5 * (1 + 5 * (95 / 90 - 1)))
    assert cert.reference_price == 95


def test_multiple_resets_same_day():
    cert = FactorCertificate(Direction.LONG, 5, 100, initial_value=10,
                             reset_threshold=0.10, financing=NO_COST, fee=0)
    events = cert.daily_update(DailyBar(D0, 100, 100, 80, 80))
    assert sum(e.kind == "reset" for e in events) == 2          # 90 y 81
    v = 10 * 0.5 * 0.5 * (1 + 5 * (80 / 81 - 1))
    assert cert.value == pytest.approx(v)
    assert not cert.terminated


def test_intraday_reset_short():
    cert = FactorCertificate(Direction.SHORT, 5, 100, initial_value=10,
                             reset_threshold=0.10, financing=NO_COST, fee=0)
    cert.daily_update(DailyBar(D0, 100, 112, 99, 105))
    assert cert.value == pytest.approx(5 * (1 - 5 * (105 / 110 - 1)))


def test_gap_beyond_threshold_can_wipe_out():
    cert = FactorCertificate(Direction.LONG, 5, 100, initial_value=10,
                             reset_threshold=0.10, financing=NO_COST, fee=0)
    cert.daily_update(DailyBar(D0, 75, 76, 74, 75))             # gap −25 % → 1 − 1,25 < 0
    assert cert.terminated and cert.price(80) == 0.0


def test_intraday_price_between_updates():
    cert = FactorCertificate(Direction.LONG, 3, 100, initial_value=10)
    assert cert.price(102) == pytest.approx(10 * 1.06)


def test_invalid_leverage():
    with pytest.raises(ValueError):
        FactorCertificate(Direction.LONG, 12, 100)
