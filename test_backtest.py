"""Pruebas: python -m unittest test_backtest -v"""

import unittest

from backtest import (Backtester, Order, Position, simulate_entry, simulate_exit,
                      size_position, summarize)
from config import BacktestConfig, StrategyConfig
from data import Bar, clean_bars, synthetic_bars
from indicators import (atr_wilder, daily_vwap, ema, higher_tf_trend, relative_volatility,
                        same_slot_volume_baseline)
from strategy import Bias, Plan

CFG = BacktestConfig(slippage=0.0)


def plan(direction=1, worst=100.0, stop=98.0, target=104.0):
    return Plan(direction, "breakout_retest", "x", "pivot_high", 99.0, 0, 1, 2,
                worst - 0.5 * direction, worst, stop, target, "2R", 2.0, abs(worst - stop),
                Bias(0, 0, 0, 0, {}))


def bar(o, h, l, c, t=0):
    return Bar(t, o, h, l, c, 100.0)


class Indicators(unittest.TestCase):
    def test_ema_seeded_with_sma(self):
        out = ema([1, 2, 3, 4, 5], 3)
        self.assertEqual(out[:2], [None, None])
        self.assertAlmostEqual(out[2], 2.0)
        self.assertAlmostEqual(out[3], 0.5 * 4 + 0.5 * 2.0)

    def test_atr_wilder(self):
        bars = [bar(10, 11, 9, 10), bar(10, 12, 10, 11), bar(11, 11, 8, 9), bar(9, 10, 9, 10)]
        out = atr_wilder(bars, 2)
        self.assertIsNone(out[1])
        self.assertAlmostEqual(out[2], (2 + 3) / 2)          # TR1=2, TR2=3
        self.assertAlmostEqual(out[3], (2.5 * 1 + 1) / 2)    # TR3=1

    def test_vwap_resets_daily(self):
        day = 86_400_000
        bars = [Bar(0, 10, 10, 10, 10, 1), Bar(900_000, 20, 20, 20, 20, 1), Bar(day, 30, 30, 30, 30, 2)]
        vwap, n = daily_vwap(bars)
        self.assertEqual(vwap, [10, 15, 30])
        self.assertEqual(n, [1, 2, 1])

    def test_volume_baseline_uses_previous_days_only(self):
        step, day = 900_000, 86_400_000
        bars = [Bar(d * day, 1, 1, 1, 1, v) for d, v in enumerate([10, 20, 30])]
        out = same_slot_volume_baseline(bars, 2, 15)
        self.assertEqual(out, [None, None, 15])


    def test_higher_tf_trend_uses_closed_blocks_only(self):
        step = 15 * 60_000
        # 4 h = 16 velas de 15m; EMA de 2 bloques. Cierres de bloque: 10, 20, 12.
        closes = [10] * 16 + [20] * 16 + [12] * 16
        bars = [bar(c, c, c, c, t=k * step) for k, c in enumerate(closes)]
        out = higher_tf_trend(bars, 240, 2, 15)
        self.assertIsNone(out[30])            # el 2.º bloque aún no ha cerrado
        self.assertEqual(out[31], 1)          # semilla SMA(10, 20) = 15 y cierre 20 > 15
        self.assertEqual(out[46], 1)          # se mantiene hasta que cierra el 3.er bloque
        self.assertEqual(out[47], -1)         # EMA = 2/3·12 + 1/3·15 = 13 y cierre 12 < 13

    def test_relative_volatility_window(self):
        bars = [bar(100, 100, 100, 100, t=k) for k in range(5)]
        atr = [None, 1.0, 1.0, 2.0, 4.0]
        out = relative_volatility(bars, atr, 3)
        self.assertEqual(out[:3], [None, None, None])
        self.assertAlmostEqual(out[3], 2.0)   # mediana(1, 1, 2) = 1
        self.assertAlmostEqual(out[4], 2.0)   # mediana(1, 2, 4) = 2


class Execution(unittest.TestCase):
    def test_market_fill_inside_zone(self):
        res = simulate_entry(Order(plan(), 0, 2), bar(99.5, 100, 99, 99.8), 1, CFG)
        self.assertEqual(res, ("fill", 99.5, CFG.taker_fee, False))

    def test_cancel_when_opening_beyond_stop(self):
        res = simulate_entry(Order(plan(), 0, 2), bar(97.9, 99, 97, 98), 1, CFG)
        self.assertEqual(res, ("cancel", "opened_beyond_stop"))

    def test_limit_fill_after_gap_up(self):
        res = simulate_entry(Order(plan(), 0, 2), bar(101, 102, 99.9, 101), 1, CFG)
        self.assertEqual(res, ("fill", 100.0, CFG.maker_fee, True))

    def test_cancel_if_target_reached_before_fill(self):
        res = simulate_entry(Order(plan(), 0, 2), bar(101, 104.5, 100.5, 104), 1, CFG)
        self.assertEqual(res, ("cancel", "target_reached_before_fill"))

    def test_short_mirror(self):
        p = plan(direction=-1, worst=100.0, stop=102.0, target=96.0)
        self.assertEqual(simulate_entry(Order(p, 0, 2), bar(100.5, 101, 99, 100), 1, CFG)[0], "fill")
        self.assertEqual(simulate_entry(Order(p, 0, 2), bar(102.1, 103, 101, 102), 1, CFG)[1],
                         "opened_beyond_stop")

    def _pos(self, entry_index=0, limit=False):
        p = plan()
        return Position(1, 1.0, 100.0, entry_index, "market", p.stop, p.target, 2.0, p, limit)

    def test_stop_has_priority_over_target(self):
        out = simulate_exit(self._pos(), bar(100, 105, 97, 101), 1, CFG)
        self.assertEqual(out[1], "stop")

    def test_gap_through_stop_fills_at_open(self):
        out = simulate_exit(self._pos(), bar(96, 97, 95, 96), 1, CFG)
        self.assertEqual(out[:2], (96, "stop_gap"))

    def test_no_target_on_limit_fill_bar(self):
        out = simulate_exit(self._pos(entry_index=1, limit=True), bar(101, 105, 99.9, 101), 1, CFG)
        self.assertIsNone(out)

    def test_time_exit(self):
        out = simulate_exit(self._pos(), bar(100, 101, 99, 100.5), CFG.max_hold_bars, CFG)
        self.assertEqual(out[1], "time")


class Sizing(unittest.TestCase):
    def test_risk_includes_costs(self):
        cfg = BacktestConfig()
        qty, notional, risk, why = size_position(100, 100_000, 99_500, cfg)
        self.assertIsNone(why)
        self.assertAlmostEqual(risk, 1.0, places=6)          # 1 % de 100
        self.assertLess(qty * 500, 1.0)                     # parte del riesgo va a costes

    def test_leverage_cap(self):
        qty, notional, _, _ = size_position(100, 100_000, 99_990, BacktestConfig())
        self.assertAlmostEqual(notional, 500)

    def test_min_notional(self):
        cfg = BacktestConfig(risk_per_trade_pct=0.01)
        self.assertEqual(size_position(100, 100_000, 95_000, cfg)[3], "below_min_notional")


class NoLookAhead(unittest.TestCase):
    """Cortar los datos no puede cambiar ninguna operación ya cerrada antes del corte."""

    def test_prefix_invariance(self):
        bars = synthetic_bars(days=45, seed=3)
        scfg, bcfg = StrategyConfig(), BacktestConfig()
        full = Backtester(bars, scfg, bcfg).run()["trades"]
        self.assertGreater(len(full), 5)
        for frac in (0.5, 0.7, 0.9):
            cut = int(len(bars) * frac)
            part = Backtester(bars[:cut], scfg, bcfg).run()["trades"]
            key = lambda t: (t.entry_index, t.exit_index, t.direction, t.entry_price,
                             t.exit_price, round(t.net_pnl, 6))
            a = [key(t) for t in full if t.exit_index < cut - 1]
            b = [key(t) for t in part if t.exit_reason != "end_of_data"]
            self.assertEqual(a, b, f"look-ahead detectado al cortar en {frac}")

    def _assert_prefix_invariant(self, bars, scfg, min_trades):
        bcfg = BacktestConfig()
        full = Backtester(bars, scfg, bcfg).run()["trades"]
        self.assertGreater(len(full), min_trades)
        for frac in (0.5, 0.7, 0.9):
            cut = int(len(bars) * frac)
            part = Backtester(bars[:cut], scfg, bcfg).run()["trades"]
            key = lambda t: (t.entry_index, t.exit_index, t.direction, t.entry_price,
                             t.exit_price, round(t.net_pnl, 6))
            a = [key(t) for t in full if t.exit_index < cut - 1]
            b = [key(t) for t in part if t.exit_reason != "end_of_data"]
            self.assertEqual(a, b, f"look-ahead al cortar en {frac}")

    def test_prefix_invariance_with_regime_filters(self):
        scfg = StrategyConfig(use_regime_trend=True, use_regime_vol=True,
                              regime_vol_window_bars=96 * 7)
        self._assert_prefix_invariant(synthetic_bars(days=120, seed=3), scfg, 25)

    def test_prefix_invariance_fade_mode(self):
        self._assert_prefix_invariant(synthetic_bars(days=60, seed=3), StrategyConfig(mode="fade"), 10)

    def test_prefix_invariance_1h(self):
        bars = synthetic_bars(days=360, seed=3, interval_minutes=60)
        scfg = StrategyConfig(interval_minutes=60, vwap_min_bars_in_day=1)
        self._assert_prefix_invariant(bars, scfg, 10)

    def test_prefix_invariance_with_breakout_filters(self):
        scfg = StrategyConfig(breakout_buffer_atr=0.3, breakout_min_rel_volume=1.2)
        self._assert_prefix_invariant(synthetic_bars(days=180, seed=3), scfg, 15)


class Sanity(unittest.TestCase):
    def test_random_walk_has_no_edge_before_costs(self):
        """Sin deriva, la media de R antes de costes debe rondar cero en muchas semillas."""
        total_r, n = 0.0, 0
        for seed in range(12):
            bars = synthetic_bars(days=60, seed=100 + seed, drift_scale=0.0, with_taker=False)
            cfg = BacktestConfig(taker_fee=0, maker_fee=0, slippage=0, default_hourly_funding=0)
            for t in Backtester(bars, StrategyConfig(), cfg).run()["trades"]:
                total_r += t.r_multiple
                n += 1
        self.assertGreater(n, 100)
        self.assertLess(abs(total_r / n), 0.2, f"esperanza {total_r / n:.3f} R en paseo aleatorio")

    def test_fade_random_walk_has_no_edge_before_costs(self):
        total_r, n = 0.0, 0
        for seed in range(12):
            bars = synthetic_bars(days=60, seed=100 + seed, drift_scale=0.0, with_taker=False)
            cfg = BacktestConfig(taker_fee=0, maker_fee=0, slippage=0, default_hourly_funding=0)
            for t in Backtester(bars, StrategyConfig(mode="fade"), cfg).run()["trades"]:
                total_r += t.r_multiple
                n += 1
        self.assertGreater(n, 100)
        self.assertLess(abs(total_r / n), 0.2, f"esperanza {total_r / n:.3f} R en paseo aleatorio")

    def test_fade_plans_oppose_failed_breakout(self):
        bars = synthetic_bars(days=30, seed=4)
        for t in Backtester(bars, StrategyConfig(mode="fade"), BacktestConfig()).run()["trades"]:
            self.assertEqual(t.setup, "failed_breakout_fade")
            d = 1 if t.direction == "largo" else -1
            self.assertGreater(d * (t.entry_price - t.stop), 0)

    def test_accounting_matches_equity(self):
        bars = synthetic_bars(days=30, seed=5)
        res = Backtester(bars, StrategyConfig(), BacktestConfig()).run()
        net = sum(t.net_pnl for t in res["trades"])
        self.assertAlmostEqual(res["final_equity"], 100 + net, places=4)
        s = summarize(res["trades"], res["equity"], bars)
        self.assertEqual(s["trades"], len(res["trades"]))

    def test_funding_hours_per_interval(self):
        for minutes, per_bar in ((60, 1), (240, 4)):
            bars = synthetic_bars(days=240, seed=5, interval_minutes=minutes)
            scfg = StrategyConfig(interval_minutes=minutes, vwap_min_bars_in_day=1)
            res = Backtester(bars, scfg, BacktestConfig()).run()
            self.assertGreater(len(res["trades"]), 3)
            held = sum(t.exit_index - t.entry_index for t in res["trades"])
            self.assertEqual(res["funding_hours"], per_bar * held)
            net = sum(t.net_pnl for t in res["trades"])
            self.assertAlmostEqual(res["final_equity"], 100 + net, places=4)

    def test_clean_bars(self):
        bars = [Bar(900_000, 1, 2, 0.5, 1.5, 1), Bar(0, 1, 2, 0.5, 1.5, 1), Bar(0, 1, 2, 0.5, 1.5, 1),
                Bar(3 * 900_000, 1, 0.9, 0.5, 1, 1), Bar(4 * 900_000, 1, 2, 0.5, 1, 1)]
        out, rep = clean_bars(bars)
        self.assertEqual([b.t for b in out], [0, 900_000, 3_600_000])
        self.assertEqual(rep["dropped_invalid"], 1)
        self.assertEqual(rep["missing_bars"], 2)


class Parsers(unittest.TestCase):
    def test_binance_zip_with_and_without_header(self):
        import io
        import zipfile
        import data
        rows = "1704067200000,42000,42100,41900,42050,10.5,1704068099999,0,100,6.0,0,0\n"
        for content in ("open_time,open,high,low,close,volume,close_time,quote_volume,count,"
                        "taker_buy_volume,taker_buy_quote_volume,ignore\n" + rows,
                        rows.replace("1704067200000", "1704067200000000")):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("k.csv", content)
            out = data._parse_binance_csv(buf.getvalue())
            self.assertEqual(len(out), 1)
            self.assertEqual((out[0].t, out[0].c, out[0].tb), (1704067200000, 42050.0, 6.0))

    def test_binance_funding_spread_hourly(self):
        import io
        import zipfile
        from unittest import mock
        import data
        content = ("calc_time,funding_interval_hours,last_funding_rate\n"
                   "1612137600001,8,0.0008\n")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("f.csv", content)
        with mock.patch.object(data, "_get_bytes", return_value=buf.getvalue()):
            out = data.download_binance_funding("BTCUSDT", "2021-02", "2021-02")
        t = 1612137600000
        self.assertEqual(sorted(out), [t - k * 3_600_000 for k in range(7, -1, -1)])
        self.assertAlmostEqual(sum(out.values()), 0.0008)

    def test_interval_label(self):
        import data
        self.assertEqual([data.interval_label(m) for m in (15, 60, 240, 1440)], ["15m", "1h", "4h", "1d"])

    def test_hyperliquid_candles_and_funding(self):
        from unittest import mock
        import data
        step = 900_000
        now = 1_800_000_000_000 // step * step
        candles = [{"t": now - 2 * step, "T": now - step - 1, "o": "1", "h": "2", "l": "0.5", "c": "1.5",
                    "v": "3", "n": 1, "i": "15m", "s": "BTC"},
                   {"t": now - step, "T": now - 1, "o": "1.5", "h": "2", "l": "1", "c": "1.8",
                    "v": "4", "n": 1, "i": "15m", "s": "BTC"},
                   {"t": now, "T": now + step - 1, "o": "1.8", "h": "2", "l": "1", "c": "1.9",
                    "v": "1", "n": 1, "i": "15m", "s": "BTC"}]
        calls = iter([candles, []])
        with mock.patch.object(data, "_post_json", side_effect=lambda *a, **k: next(calls)), \
                mock.patch.object(data, "now_ms", return_value=now + 60_000), \
                mock.patch.object(data.time, "sleep"):
            out = data.download_hl_candles("BTC")
        self.assertEqual([b.t for b in out], [now - 2 * step, now - step])  # vela en curso fuera
        funding = [{"coin": "BTC", "fundingRate": "0.0000125", "premium": "0", "time": 3_600_000 * 10 + 5}]
        calls = iter([funding, []])
        with mock.patch.object(data, "_post_json", side_effect=lambda *a, **k: next(calls)), \
                mock.patch.object(data.time, "sleep"):
            self.assertEqual(data.download_hl_funding("BTC", 0, 3_600_000 * 11), {36_000_000: 0.0000125})


class Trend(unittest.TestCase):
    DAY = 86_400_000

    def _bars(self, closes):
        out = []
        for k, c in enumerate(closes):
            prev = closes[k - 1] if k else c
            out.append(Bar(k * self.DAY, prev, max(prev, c) + 0.5, min(prev, c) - 0.5, c, 100.0))
        return out

    def _run(self, bars, equity=100.0, **kw):
        from trend import TrendBacktester, TrendConfig
        cfg = BacktestConfig(slippage=0.0, default_hourly_funding=0.0, initial_equity=equity)
        tcfg = TrendConfig(entry_bars=5, exit_bars=3, atr_period=3, **kw)
        return TrendBacktester(bars, tcfg, cfg).run()

    def test_long_entry_next_open_and_channel_exit(self):
        closes = [100] * 8 + [101, 102, 103, 104, 105, 106, 107, 100, 99, 99]
        res = self._run(self._bars(closes))
        t = res["trades"][0]
        self.assertEqual(t.direction, "largo")
        self.assertEqual(t.entry_index, 9)                  # señal al cierre de 8
        self.assertEqual(t.entry_price, 101.0)               # apertura de 9 = cierre de 8
        self.assertEqual(t.exit_reason, "channel")
        self.assertEqual(t.exit_index, 16)                  # cierre 100 en 15 < mínimo 3 previas
        self.assertEqual(t.exit_price, 100.0)

    def test_initial_stop_two_atr(self):
        from indicators import atr_wilder
        closes = [100] * 8 + [101, 102, 90, 90]
        bars = self._bars(closes)
        res = self._run(bars)
        t = res["trades"][0]
        atr = atr_wilder(bars, 3)[8]
        self.assertAlmostEqual(t.stop, 101.0 - 2 * atr, places=3)
        self.assertIn(t.exit_reason, ("stop", "stop_gap"))

    def test_reversal_same_open(self):
        # Stop lejano (10 ATR) para que la caída a 95 no lo toque: sale por señal contraria.
        closes = [100] * 8 + [101, 102, 103, 95, 95, 95]
        res = self._run(self._bars(closes), equity=10_000.0, stop_atr=10.0)
        first, second = res["trades"][:2]
        self.assertEqual((first.direction, first.exit_reason, first.exit_index), ("largo", "channel", 12))
        self.assertEqual((second.direction, second.entry_index), ("corto", 12))

    def test_prefix_invariance_and_accounting(self):
        from trend import TrendBacktester, TrendConfig
        bars = synthetic_bars(days=1500, seed=11, interval_minutes=1440)
        bcfg, tcfg = BacktestConfig(), TrendConfig()
        res = TrendBacktester(bars, tcfg, bcfg).run()
        full = res["trades"]
        self.assertGreater(len(full), 15)
        net = sum(t.net_pnl for t in full)
        self.assertAlmostEqual(res["final_equity"], 100 + net, places=4)
        held = sum(t.exit_index - t.entry_index for t in full)
        self.assertEqual(res["funding_hours"], 24 * held)
        for frac in (0.5, 0.7, 0.9):
            cut = int(len(bars) * frac)
            part = TrendBacktester(bars[:cut], tcfg, bcfg).run()["trades"]
            key = lambda t: (t.entry_index, t.exit_index, t.direction, t.entry_price,
                             t.exit_price, round(t.net_pnl, 6))
            a = [key(t) for t in full if t.exit_index < cut - 1]
            b = [key(t) for t in part if t.exit_reason != "end_of_data"]
            self.assertEqual(a, b, f"look-ahead en tendencia al cortar en {frac}")

    def test_random_walk_no_edge_before_costs(self):
        from trend import TrendBacktester, TrendConfig
        total, n = 0.0, 0
        cfg = BacktestConfig(taker_fee=0, maker_fee=0, slippage=0, default_hourly_funding=0)
        for seed in range(20):
            bars = synthetic_bars(days=1000, seed=200 + seed, interval_minutes=1440,
                                  drift_scale=0.0, with_taker=False)
            for t in TrendBacktester(bars, TrendConfig(), cfg).run()["trades"]:
                total += t.r_multiple
                n += 1
        self.assertGreater(n, 200)
        self.assertLess(abs(total / n), 0.25, f"esperanza {total / n:.3f} R en paseo aleatorio")


class Cartera(unittest.TestCase):
    def test_stats(self):
        from types import SimpleNamespace as T
        from cartera import stats
        mk = lambda r: T(r_multiple=r, net_pnl=r * 10, gross_pnl=r * 10 + 1, risk_usd=10)
        s = stats([mk(x) for x in (-1, -1, 3, 10)])
        self.assertEqual((s["n"], s["E"], s["PF"], s["acierto"]), (4, 2.75, 6.5, 50.0))
        self.assertEqual((s["top5pct_n"], s["sin_top5pct_R"]), (1, 1.0))
        self.assertEqual(s["E_bruto"], 2.85)
        self.assertEqual(stats([]), {"n": 0})


if __name__ == "__main__":
    unittest.main()
