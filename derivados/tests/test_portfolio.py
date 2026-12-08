from datetime import date, timedelta

import pytest

from core.config import FinancingConfig
from core.models import DailyBar, Direction, OptionType
from data.cache import CachedProvider
from data.fake_provider import FakeProvider, bars_from_closes, business_days
from portfolio.db import Repository
from portfolio.replay import ReplayController
from portfolio.simulator import PortfolioSimulator, TradingError
from products.factor import FactorCertificate
from products.knockout import KnockOut
from products.serialization import from_dict, to_dict
from products.warrant import Warrant

START = date(2026, 1, 2)          # viernes
NOFIN = FinancingConfig(0.0, 0.0)
FX = 1.25                          # USD por EUR


def make_provider(closes, ticker="AAPL", dividends=None, bars=None):
    bars = bars or bars_from_closes(closes, START)
    fx = [DailyBar(b.date, FX, FX, FX, FX) for b in bars]
    return FakeProvider({ticker: bars, "EURUSD=X": fx}, {ticker: "USD"},
                        {ticker: dividends or {}})


def make_sim(provider, today=date(2026, 6, 1)):
    return PortfolioSimulator(Repository(":memory:"), provider, clock=lambda: today)


# --- abrir / cerrar -----------------------------------------------------------
def test_open_close_with_spread_fx_and_commission():
    prov = make_provider([200, 210])
    sim = make_sim(prov)
    acc = sim.create_account("t")
    ko = KnockOut(Direction.LONG, 150, ratio=0.1, financing=NOFIN)
    pid = sim.open_position(acc, "AAPL", ko, 10, on=START)
    ask_eur = 5 * 1.0025 / FX
    cost = 10 * ask_eur + 1
    assert sim.repo.get_account(acc).cash == pytest.approx(1000 - cost)

    pnl = sim.close_position(pid, on=START + timedelta(days=3))       # lunes, S=210
    proceeds = 10 * 6 * 0.9975 / FX - 1
    assert pnl == pytest.approx(proceeds - cost)
    assert sim.repo.get_account(acc).cash == pytest.approx(1000 - cost + proceeds)
    trades = sim.repo.list_trades(acc)
    assert [t["side"] for t in trades] == ["buy", "sell"]
    assert sim.snapshot(acc, START + timedelta(days=3)).realized_pnl == pytest.approx(pnl)


def test_insufficient_funds():
    sim = make_sim(make_provider([200]))
    acc = sim.create_account("t", initial_balance=10)
    with pytest.raises(TradingError, match="Saldo insuficiente"):
        sim.open_position(acc, "AAPL", KnockOut(Direction.LONG, 150, 0.1), 10, on=START)


def test_cannot_buy_beyond_barrier_or_fractional():
    sim = make_sim(make_provider([100]))
    acc = sim.create_account("t")
    with pytest.raises(TradingError):
        sim.open_position(acc, "AAPL", KnockOut(Direction.LONG, 120, 0.1), 1, on=START)
    with pytest.raises(TradingError):
        sim.open_position(acc, "AAPL", KnockOut(Direction.LONG, 50, 0.1), 1.5, on=START)


# --- proceso diario -------------------------------------------------------------
def test_daily_financing_over_weekend():
    sim = make_sim(make_provider([200, 201]))
    acc = sim.create_account("t")
    pid = sim.open_position(acc, "AAPL", KnockOut(Direction.LONG, 150, 0.1), 1, on=START)
    sim.run_daily(acc, START + timedelta(days=3))
    strike = sim.repo.get_position(pid).product["strike"]
    assert strike == pytest.approx(150 * (1 + 0.065 / 365) ** 3)
    assert sim.repo.get_position(pid).last_update == START + timedelta(days=3)


def test_knockout_by_intraday_low_settles_position():
    days = business_days(START, 3)
    bars = [DailyBar(days[0], 200, 201, 199, 200),
            DailyBar(days[1], 200, 202, 149, 195),       # mínimo toca 150, cierre 195
            DailyBar(days[2], 195, 196, 194, 195)]
    sim = make_sim(make_provider(None, bars=bars))
    acc = sim.create_account("t")
    pid = sim.open_position(acc, "AAPL", KnockOut(Direction.LONG, 150, 0.1, financing=NOFIN),
                            10, on=days[0])
    cash_before = sim.repo.get_account(acc).cash
    events = sim.run_daily(acc, days[2])
    pos = sim.repo.get_position(pid)
    assert pos.status == "knocked_out" and pos.close_date == days[1]
    assert pos.realized_pnl_eur == pytest.approx(-pos.open_cost_eur)
    assert sim.repo.get_account(acc).cash == pytest.approx(cash_before)   # residual 0
    assert any(e.kind == "knock_out" for e in events)
    assert sim.repo.list_events(acc, ("knock_out",))
    with pytest.raises(TradingError):
        sim.close_position(pid, days[2])


def test_knockout_with_buffer_pays_residual():
    days = business_days(START, 2)
    bars = [DailyBar(days[0], 200, 201, 199, 200), DailyBar(days[1], 200, 200, 150, 160)]
    sim = make_sim(make_provider(None, bars=bars))
    acc = sim.create_account("t")
    sim.open_position(acc, "AAPL", KnockOut(Direction.LONG, 150, 0.1, barrier_buffer_pct=0.1,
                                            financing=NOFIN), 10, on=days[0])
    cash_before = sim.repo.get_account(acc).cash
    sim.run_daily(acc, days[1])
    assert sim.repo.get_account(acc).cash == pytest.approx(cash_before + 10 * 1.5 / FX)


def test_close_processes_pending_ko_first():
    days = business_days(START, 2)
    bars = [DailyBar(days[0], 200, 201, 199, 200), DailyBar(days[1], 200, 200, 140, 190)]
    sim = make_sim(make_provider(None, bars=bars))
    acc = sim.create_account("t")
    pid = sim.open_position(acc, "AAPL", KnockOut(Direction.LONG, 150, 0.1), 1, on=days[0])
    with pytest.raises(TradingError, match="liquidó"):
        sim.close_position(pid, days[1])


def test_dividend_adjusts_strike_when_enabled():
    days = business_days(START, 2)
    prov = make_provider([200, 200], dividends={days[1]: 2.0})
    for flag, expected in ((True, 148.0), (False, 150.0)):
        sim = make_sim(prov)
        acc = sim.create_account("t", apply_dividends=flag)
        pid = sim.open_position(acc, "AAPL", KnockOut(Direction.LONG, 150, 0.1,
                                                      financing=NOFIN), 1, on=days[0])
        sim.run_daily(acc, days[1])
        assert sim.repo.get_position(pid).product["strike"] == pytest.approx(expected)


def test_unrealized_pnl_snapshot():
    sim = make_sim(make_provider([200, 220]))
    acc = sim.create_account("t")
    pid = sim.open_position(acc, "AAPL", KnockOut(Direction.LONG, 150, 0.1, financing=NOFIN),
                            10, on=START)
    d1 = START + timedelta(days=3)
    sim.run_daily(acc, d1)
    snap = sim.snapshot(acc, d1)
    value = 10 * 7 * 0.9975 / FX
    cost = sim.repo.get_position(pid).open_cost_eur
    assert snap.positions_value == pytest.approx(value)
    assert snap.unrealized_pnl == pytest.approx(value - 1 - cost)
    assert snap.equity == pytest.approx(snap.cash + value)
    assert snap.positions[0].leverage == pytest.approx(220 * 0.1 / 7)


def test_factor_through_simulator_uses_current_price():
    sim = make_sim(make_provider([200, 210]))
    acc = sim.create_account("t")
    cert = FactorCertificate(Direction.LONG, 2, reference_price=1, initial_value=10,
                             financing=NOFIN, fee=0)
    pid = sim.open_position(acc, "AAPL", cert, 1, on=START)
    sim.run_daily(acc, START + timedelta(days=3))
    assert sim.repo.get_position(pid).product["value"] == pytest.approx(10 * 1.1)


def test_warrant_expiry_settles():
    days = business_days(START, 3)
    sim = make_sim(make_provider([100, 105, 110]))
    acc = sim.create_account("t")
    w = Warrant(OptionType.CALL, 100, days[2], 0.3, ratio=0.1)
    pid = sim.open_position(acc, "AAPL", w, 10, on=days[0])
    sim.run_daily(acc, days[2])
    pos = sim.repo.get_position(pid)
    assert pos.status == "expired"
    assert pos.close_price_eur == pytest.approx(1.0 / FX)


# --- replay ------------------------------------------------------------------------
def test_replay_no_lookahead_and_ko_on_right_day():
    days = business_days(START, 8)
    bars = [DailyBar(d, 200, 201, 199, 200) for d in days]
    bars[5] = DailyBar(days[5], 200, 201, 100, 200)               # KO el 6.º día
    sim = make_sim(make_provider(None, bars=bars))
    rp = ReplayController(sim)
    acc = rp.start("replay", START, "AAPL")
    assert rp.current_date(acc) == days[0]
    pid = sim.open_position(acc, "AAPL", KnockOut(Direction.LONG, 150, 0.1), 1)
    rp.advance(acc, 4)
    assert rp.current_date(acc) == days[4]
    assert sim.repo.get_position(pid).status == "open"
    assert sim.repo.get_position(pid).last_update == days[4]
    ev = rp.advance(acc, 1)
    assert rp.current_date(acc) == days[5]
    assert any(e.kind == "knock_out" for e in ev)
    assert sim.repo.get_position(pid).status == "knocked_out"


def test_replay_stops_at_end_of_data():
    sim = make_sim(make_provider([100, 101, 102]), today=START + timedelta(days=30))
    rp = ReplayController(sim)
    acc = rp.start("r", START, "AAPL")
    rp.advance(acc, 10)
    assert rp.current_date(acc) == business_days(START, 3)[-1]
    assert rp.next_trading_day(acc) is None


def test_replay_start_snaps_to_previous_session():
    sim = make_sim(make_provider([100, 101, 102]))
    acc = ReplayController(sim).start("r", START + timedelta(days=1), "AAPL")   # sábado
    assert sim.repo.get_account(acc).current_date == START


# --- serialización y caché ------------------------------------------------------------
@pytest.mark.parametrize("p", [
    KnockOut(Direction.SHORT, 120, 0.01, 0.03, FinancingConfig(0.03, 0.02), 0.004),
    FactorCertificate(Direction.LONG, 5, 100, 7.5, 0.08, fee=0.005),
    Warrant(OptionType.PUT, 90, date(2027, 3, 19), 0.35, 0.1, 0.03, 0.01)])
def test_serialization_roundtrip(p):
    q = from_dict(to_dict(p))
    assert to_dict(q) == to_dict(p)
    assert q.price(100, date(2026, 6, 1)) == pytest.approx(p.price(100, date(2026, 6, 1)))


def test_cache_only_fetches_missing_ranges(tmp_path):
    inner = make_provider(list(range(100, 140)))
    days = business_days(START, 40)
    cache = CachedProvider(inner, str(tmp_path / "c.db"), today=date(2026, 6, 1))
    a = cache.get_history("AAPL", days[0], days[10])
    n = len(inner.calls)
    b = cache.get_history("AAPL", days[2], days[8])
    assert len(inner.calls) == n and b == a[2:9]
    cache.get_history("AAPL", days[0], days[20])
    assert inner.calls[-1][2] == days[10] + timedelta(days=1)       # solo el tramo nuevo
    assert len(cache.get_history("AAPL", days[0], days[20])) == 21
    assert cache.get_currency("AAPL") == "USD"
    assert cache.get_fx_rate("USD", days[5]) == FX


def test_cache_never_marks_today_as_complete(tmp_path):
    days = business_days(START, 5)
    inner = make_provider([1, 2, 3, 4, 5])
    cache = CachedProvider(inner, str(tmp_path / "c.db"), today=days[4])
    cache.get_history("AAPL", days[0], days[4])
    n = len(inner.calls)
    cache.get_history("AAPL", days[0], days[4])
    assert len(inner.calls) == n + 1                                 # vuelve a pedir hoy
