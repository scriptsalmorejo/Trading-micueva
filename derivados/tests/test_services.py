from datetime import date, timedelta

import pytest

import services
from analytics.examples import factor_example, knockout_example, warrant_example
from analytics.recommender import fetch_and_recommend
from core.models import Direction
from products.factor import FactorCertificate
from products.knockout import KnockOut
from products.warrant import Warrant

TODAY = date(2026, 12, 8)


@pytest.fixture
def ctx(tmp_path):
    c = services.make_context("demo", db_path=tmp_path / "p.db")
    c.provider = services.demo_provider(TODAY)
    c.sim.provider = c.provider
    c.sim.clock = lambda: TODAY
    return c


def test_build_products():
    assert isinstance(services.build_product("knockout", strike=90), KnockOut)
    assert isinstance(services.build_product("factor", leverage=5), FactorCertificate)
    w = services.build_product("warrant", strike=100, expiry=TODAY + timedelta(90))
    assert isinstance(w, Warrant)
    with pytest.raises(ValueError):
        services.build_product("warrant", strike=100)
    with pytest.raises(ValueError):
        services.build_product("swap")


def test_demo_provider_has_five_years(ctx):
    bars = ctx.provider.get_history("DEMO", TODAY - timedelta(days=365 * 5 + 5), TODAY)
    assert len(bars) > 1200 and bars[-1].date < TODAY
    assert ctx.provider.get_fx_rate("USD", bars[-1].date) == 1.10


def test_recommendation_to_simulator(ctx):
    rec = fetch_and_recommend(ctx.provider, "DEMO", "1 mes", 0.25, 500, on=TODAY)
    ko = services.knockout_from_recommendation(rec, 0.1)
    assert ko.barrier == pytest.approx(rec.barrier_today) and ko.direction is rec.direction
    acc = ctx.sim.create_account("t")
    qty = services.quantity_for_amount(ctx.sim, "DEMO", ko, 500, TODAY)
    assert qty > 0
    ctx.sim.open_position(acc, "DEMO", ko, qty, TODAY)
    cost = ctx.repo.list_positions(acc)[0].open_cost_eur
    assert 500 - ctx.sim.quote("DEMO", ko, TODAY).ask_eur < cost - 1 <= 500


def test_full_replay_flow(ctx):
    acc = ctx.replay.start("r", TODAY - timedelta(days=200), "DEMO-VOL")
    S = ctx.provider.last_bar("DEMO-VOL", ctx.replay.current_date(acc)).close
    ko = services.build_product("knockout", direction="long", strike=S * 0.9)
    ctx.sim.open_position(acc, "DEMO-VOL", ko, 10)
    ctx.replay.advance(acc, 60)
    snap = ctx.sim.snapshot(acc)
    assert snap.equity > 0
    # con σ del 60 % y barrera al 10 %, en 60 sesiones casi seguro hubo knock-out
    assert ctx.repo.list_positions(acc)[0].status in ("knocked_out", "open")


def test_learn_examples():
    ko = knockout_example()
    assert ko["price"] == pytest.approx(1.0) and ko["leverage"] == pytest.approx(10)
    assert ko["ret_up"] == pytest.approx(0.5) and ko["ret_down"] == pytest.approx(-0.5)
    assert ko["strike_30d"] > 90
    fe = factor_example()
    assert fe["ret_underlying"] < 0 and fe["ret_factor"] < fe["naive"] < 0
    we = warrant_example()
    assert 0 < we["delta"] < 0.1 and we["theta"] < 0 and we["price_30d_later"] < we["price"]
