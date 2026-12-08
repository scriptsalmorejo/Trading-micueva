import math
import random
from datetime import date, timedelta

import pytest

from analytics.barrier import (HORIZONS, barrier_at_horizon, leverage, prob_knockout,
                               prob_touch, sigma_cone, solve_barrier)
from analytics.checker import check_position
from analytics.empirical import empirical_touch_rate
from analytics.recommender import build_scenarios, recommend
from analytics.trend import trend_signal
from analytics.volatility import estimate_vol
from core.config import FinancingConfig
from core.models import DailyBar, Direction
from data.fake_provider import bars_from_closes, business_days, synthetic_bars

L, Sh = Direction.LONG, Direction.SHORT
NOFIN = FinancingConfig(0, 0)
D0 = date(2021, 1, 4)


# --- fórmula de barrera ----------------------------------------------------------
def test_prob_touch_known_value():
    # 2·N(−ln(100/90)/0,2) = 2·N(−0,5268) ≈ 0,5983
    assert prob_touch(100, 90, 0.2, 1.0) == pytest.approx(0.5983, abs=1e-3)
    assert prob_touch(100, 90, 0.2, 1.0) == pytest.approx(prob_touch(90, 100, 0.2, 1.0))


@pytest.mark.parametrize("direction", [L, Sh])
@pytest.mark.parametrize("p", [0.10, 0.25, 0.45])
@pytest.mark.parametrize("horizon", list(HORIZONS))
def test_barrier_roundtrip(direction, p, horizon):
    days = HORIZONS[horizon]
    B0, BT = solve_barrier(150, 0.35, days, p, direction)
    assert BT == pytest.approx(barrier_at_horizon(B0, days, direction))
    assert prob_knockout(150, B0, 0.35, days, direction) == pytest.approx(p, rel=1e-9)
    assert (B0 < 150) if direction is L else (B0 > 150)


def test_financing_moves_barrier_toward_price_in_long():
    B0, BT = solve_barrier(100, 0.3, 182, 0.25, L)
    B0n, BTn = solve_barrier(100, 0.3, 182, 0.25, L, NOFIN)
    assert BT == pytest.approx(BTn)          # misma barrera final (fija la probabilidad)
    assert B0 < B0n                          # hoy hay que comprarla más lejos


def test_short_barrier_drifts_up_with_default_rates():
    assert barrier_at_horizon(100, 30, Sh) > 100


def test_monotonic_and_beyond():
    assert prob_knockout(100, 95, 0.3, 30, L) > prob_knockout(100, 85, 0.3, 30, L)
    assert prob_knockout(100, 101, 0.3, 30, L) == 1.0
    assert prob_knockout(100, 99, 0.3, 30, Sh) == 1.0


def test_leverage_and_cone():
    assert leverage(100, 80, L) == pytest.approx(5)
    assert leverage(100, 125, Sh) == pytest.approx(4)
    cone = sigma_cone(100, 0.2, 365)
    assert cone[0].low == cone[0].high == 100
    assert cone[-1].high == pytest.approx(100 * math.exp(0.2))


def test_formula_vs_monte_carlo():
    """Movimiento browniano log sin tendencia con pasos finos: la fórmula continua
    sobrestima un poco (la vigilancia discreta pierde cruces)."""
    rng = random.Random(7)
    S, B, sigma, T, n_steps, n_paths = 100.0, 90.0, 0.3, 0.25, 400, 3000
    sd = sigma * math.sqrt(T / n_steps)
    lnB = math.log(B / S)
    hits = 0
    for _ in range(n_paths):
        x = 0.0
        for _ in range(n_steps):
            x += rng.gauss(0, sd)
            if x <= lnB:
                hits += 1
                break
    theo = prob_touch(S, B, sigma, T)
    assert hits / n_paths == pytest.approx(theo, abs=0.04)
    assert hits / n_paths <= theo + 0.02


# --- volatilidad y tendencia -------------------------------------------------------
def test_vol_choice():
    calm = [100 * math.exp(0.001 * (i % 2)) for i in range(300)]
    wild = [100 * math.exp(0.03 * (i % 2)) for i in range(30)]
    v = estimate_vol(calm + wild)
    assert v.used == v.vol_30d > v.vol_1y
    assert estimate_vol(calm + wild, implied=0.4).used == 0.4


def test_trend_up_down_mixed():
    up = [100 * 1.002 ** i for i in range(260)]
    t = trend_signal(up)
    assert t.direction is L and t.score == 3 and t.strength == "clara"
    assert len(t.reasons) == 3
    down = [100 * 0.998 ** i for i in range(260)]
    assert trend_signal(down).direction is Sh and trend_signal(down).score == -3
    mixed = up[:240] + [up[239] * 0.995 ** i for i in range(1, 21)]
    tm = trend_signal(mixed)
    assert tm.strength == "débil" and abs(tm.score) == 1


# --- validación empírica -------------------------------------------------------------
def test_empirical_counts_windows():
    bars = bars_from_closes([100.0] * 30, D0)
    crash = bars[20]
    bars[20] = DailyBar(crash.date, 100, 100, 90, 100)
    r = empirical_touch_rate(bars, 0.05, 5, L, NOFIN)
    assert r.windows == 25 and r.touched == 5          # inicios 15..19
    assert r.rate == pytest.approx(0.2)
    assert empirical_touch_rate(bars, 0.05, 5, Sh, NOFIN).touched == 0


def test_empirical_includes_financing():
    bars = bars_from_closes([100.0] * 30, D0)
    assert empirical_touch_rate(bars, 0.0005, 5, L, NOFIN).touched == 0
    assert empirical_touch_rate(bars, 0.0005, 5, L).rate == 1.0   # la barrera sube y toca


# --- recomendador ------------------------------------------------------------------
@pytest.fixture(scope="module")
def five_years():
    return synthetic_bars(1260, D0, s0=100, vol=0.30, drift=0.15, seed=3)


def test_recommend_outputs(five_years):
    rec = recommend(five_years, "TEST", "1 mes", 0.25, 500)
    assert rec.direction is rec.trend.direction and not rec.direction_forced
    assert rec.p_knockout == pytest.approx(0.25)
    assert rec.range_low <= rec.barrier_today <= rec.range_high
    assert rec.leverage == pytest.approx(1 / rec.distance)
    assert len(rec.scenarios) == 13
    assert rec.empirical and rec.empirical.windows == len(five_years) - 21
    assert 0 <= rec.empirical.rate <= 1
    d = "Long" if rec.direction is L else "Short"
    assert rec.tr_text.startswith(f"En Trade Republic busca: Derivados → Knock-out → {d} → barrera entre")


def test_recommend_forced_direction(five_years):
    trend_dir = trend_signal([b.close for b in five_years]).direction
    other = Sh if trend_dir is L else L
    rec = recommend(five_years, "TEST", "3 meses", 0.10, 500, direction=other, empirical=False)
    assert rec.direction is other and rec.direction_forced


def test_lower_probability_means_further_barrier(five_years):
    r10 = recommend(five_years, "T", "1 mes", 0.10, 500, direction=L, empirical=False)
    r45 = recommend(five_years, "T", "1 mes", 0.45, 500, direction=L, empirical=False)
    assert r10.distance > r45.distance and r10.leverage < r45.leverage


def test_scenarios_math():
    sc = {round(s.move, 2): s for s in build_scenarios(100, 90, 91, L, 1000, 0.005, 1.0)}
    up = sc[0.10]
    assert up.product_return == pytest.approx(19 * 0.9975 / (10 * 1.0025) - 1)
    assert up.pnl_eur == pytest.approx(1000 * up.product_return - 2)
    assert sc[-0.10].knocked_out and sc[-0.10].pnl_eur == -1001
    assert not sc[-0.05].knocked_out


# --- comprobador -----------------------------------------------------------------------
def test_checker_alert_and_values(five_years):
    S = five_years[-1].close
    near = check_position(five_years, S * 0.97, L, 1.0)
    assert near.alert and near.p_knockout["1 mes"] > 0.5
    assert near.p_knockout["1 semana"] < near.p_knockout["6 meses"]
    far = check_position(five_years, S * 0.5, L, 1.0, ratio=0.1, fx=1.0)
    assert not far.alert
    assert far.est_value_eur == pytest.approx(S * 0.5 * 0.1)
    assert far.pnl_pct == pytest.approx(far.est_value_eur / 1.0 - 1)
    assert far.leverage == pytest.approx(2)


def test_checker_beyond_barrier(five_years):
    S = five_years[-1].close
    r = check_position(five_years, S * 1.01, L, 1.0)
    assert r.alert and all(p == 1.0 for p in r.p_knockout.values())
