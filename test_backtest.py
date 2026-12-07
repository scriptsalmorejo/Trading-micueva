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


class Pullback(unittest.TestCase):
    """Experimento 009: primer retroceso a EMA9 a favor de la tendencia de 4 h."""

    def test_rsi_wilder(self):
        from indicators import rsi_wilder
        out = rsi_wilder([float(x) for x in range(20)], 14)
        self.assertIsNone(out[13])
        self.assertEqual(out[14], 100.0)
        alt = rsi_wilder([100.0, 101.0] * 20, 14)
        self.assertAlmostEqual(alt[14], 50.0, places=6)       # 7 subidas y 7 bajadas iguales
        # La vela 15 sube 1: ganancia media (0,5·13 + 1)/14 y pérdida media 0,5·13/14.
        self.assertAlmostEqual(alt[15], 100 - 100 / (1 + (7.5 / 14) / (6.5 / 14)), places=6)

    def test_adx_warmup_and_trend(self):
        from indicators import adx_wilder
        bars = [bar(100 + k, 101 + k, 99 + k, 100.5 + k, t=k) for k in range(60)]
        out = adx_wilder(bars, 14)
        self.assertIsNone(out[26])
        self.assertIsNotNone(out[27])                       # 1.er DX en la vela 14; 14 DX -> 27
        self.assertGreater(out[-1], 90)                     # subida perfecta: ADX ~100

    def test_higher_tf_ema_closed_blocks_only(self):
        from indicators import higher_tf_ema
        step = 15 * 60_000
        closes = [10] * 16 + [20] * 16 + [12] * 16
        bars = [bar(c, c, c, c, t=k * step) for k, c in enumerate(closes)]
        out = higher_tf_ema(bars, 240, 2, 15)
        self.assertIsNone(out[30])
        self.assertEqual(out[31], 15.0)
        self.assertEqual(out[46], 15.0)
        self.assertAlmostEqual(out[47], 13.0)

    def test_madrid_session_with_dst(self):
        from datetime import datetime, timezone
        from pullback import madrid_session
        ms = lambda *a: int(datetime(*a, tzinfo=timezone.utc).timestamp() * 1000)
        self.assertEqual(madrid_session(ms(2026, 7, 1, 8, 0)), "eu")     # 10:00 CEST
        self.assertEqual(madrid_session(ms(2026, 1, 7, 8, 0)), "otra")   # 09:00 CET
        self.assertEqual(madrid_session(ms(2026, 1, 7, 14, 0)), "ny")    # 15:00 CET
        self.assertEqual(madrid_session(ms(2026, 1, 10, 14, 0)), "fin_de_semana")

    def _signals(self, bars, **kw):
        from pullback import PullbackConfig, pullback_signals
        return pullback_signals(bars, PullbackConfig(**kw))

    def test_signals_are_first_touch_after_cross_and_pass_filters(self):
        from indicators import adx_wilder, atr_wilder, ema, higher_tf_ema, rsi_wilder
        bars = synthetic_bars(days=120, seed=21)
        sig, stats = self._signals(bars)
        self.assertGreater(len(sig), 20)
        c = [b.c for b in bars]
        f, s = ema(c, 9), ema(c, 21)
        rsi, atr, adx = rsi_wilder(c, 14), atr_wilder(bars, 14), adx_wilder(bars, 14)
        t50, t200 = higher_tf_ema(bars, 240, 50, 15), higher_tf_ema(bars, 240, 200, 15)
        for i, x in sig.items():
            d = x.direction
            ok = lambda j: None not in (f[j], s[j], f[j - 1], s[j - 1])
            k = max(j for j in range(1, i) if ok(j) and (
                (f[j] > s[j] and f[j - 1] <= s[j - 1]) or (f[j] < s[j] and f[j - 1] >= s[j - 1])))
            self.assertEqual(d, 1 if f[k] > s[k] else -1)       # dirección del último cruce
            touch = lambda j: bars[j].l <= f[j] if d == 1 else bars[j].h >= f[j]
            self.assertTrue(touch(i))
            self.assertFalse(any(touch(j) for j in range(k + 1, i)), "no es el primer retroceso")
            self.assertGreater(d * (bars[i].c - s[i]), 0)
            self.assertGreater(d * (t50[i] - t200[i]), 0)
            self.assertGreater(d * (bars[i].c - t50[i]), 0)
            self.assertGreaterEqual(adx[i], 20)
            self.assertTrue(38 <= rsi[i] <= 65 if d == 1 else 35 <= rsi[i] <= 62)
            dist = max(1.5 * atr[i], 0.003 * bars[i].c)
            self.assertAlmostEqual(x.stop, bars[i].c - d * dist, places=6)
            self.assertAlmostEqual(x.target, bars[i].c + d * 2 * dist, places=6)

    def _run(self, bars, cfg=None, **kw):
        from pullback import PullbackBacktester, PullbackConfig
        return PullbackBacktester(bars, PullbackConfig(**kw), cfg or BacktestConfig()).run()

    def test_entry_next_open_and_antifomo(self):
        bars = synthetic_bars(days=120, seed=21)
        sig, _ = self._signals(bars)
        res = self._run(bars, BacktestConfig(slippage=0.0))
        self.assertGreater(len(res["trades"]), 10)
        for t in res["trades"]:
            s = sig[t.entry_index - 1]
            self.assertEqual(t.entry_price, round(bars[t.entry_index].o, 4))
            self.assertLessEqual(abs(bars[t.entry_index].o - s.ref) / s.atr, 0.35 + 1e-9)
            self.assertGreaterEqual(t.plan_reward_risk, 1.8 - 1e-3)
            self.assertIn(t.exit_reason, ("stop", "stop_gap", "target", "target_gap", "end_of_data"))
        total = (len(res["trades"]) + sum(v for k, v in res["skipped"].items() if k != "signal_while_busy")
                 + res["skipped"].get("signal_while_busy", 0))
        self.assertEqual(total, len(sig))                   # cada señal acaba en algo

    def test_prefix_invariance_and_accounting(self):
        for minutes, days in ((15, 150), (60, 500)):
            bars = synthetic_bars(days=days, seed=31, interval_minutes=minutes)
            res = self._run(bars, interval_minutes=minutes)
            full = res["trades"]
            self.assertGreater(len(full), 10)
            net = sum(t.net_pnl for t in full)
            self.assertAlmostEqual(res["final_equity"], 100 + net, places=4)
            per_bar = max(1, minutes // 60)
            held = sum(t.exit_index - t.entry_index for t in full)
            if minutes >= 60:
                self.assertEqual(res["funding_hours"], per_bar * held)
            for frac in (0.5, 0.7, 0.9):
                cut = int(len(bars) * frac)
                part = self._run(bars[:cut], interval_minutes=minutes)["trades"]
                key = lambda t: (t.entry_index, t.exit_index, t.direction, t.entry_price,
                                 t.exit_price, round(t.net_pnl, 6))
                a = [key(t) for t in full if t.exit_index < cut - 1]
                b = [key(t) for t in part if t.exit_reason != "end_of_data"]
                self.assertEqual(a, b, f"look-ahead en retroceso {minutes}m al cortar en {frac}")

    def test_session_filter_only_eu_ny(self):
        from pullback import madrid_session
        bars = synthetic_bars(days=150, seed=31)
        res = self._run(bars, session_filter=True)
        self.assertGreater(len(res["trades"]), 3)
        self.assertTrue(all(t.level_kind in ("eu", "ny") for t in res["trades"]))

    def test_random_walk_no_edge_before_costs(self):
        # Sin mechas (máximo/mínimo = apertura/cierre): las mechas del generador sintético no
        # mueven el cierre y castigan los stops, más cercanos que el objetivo (≈ −0,11 R con
        # 40 semillas); sin ellas el precio es una martingala y la esperanza debe ser ~0.
        cfg = BacktestConfig(taker_fee=0, maker_fee=0, slippage=0, default_hourly_funding=0)
        total, n = 0.0, 0
        for seed in range(20):
            raw = synthetic_bars(days=120, seed=500 + seed, drift_scale=0.0, with_taker=False)
            bars = [Bar(b.t, b.o, max(b.o, b.c), min(b.o, b.c), b.c, b.v) for b in raw]
            for t in self._run(bars, cfg)["trades"]:
                total += t.r_multiple
                n += 1
        self.assertGreater(n, 500)
        self.assertLess(abs(total / n), 0.15, f"esperanza {total / n:.3f} R en paseo aleatorio")


class CarteraConjunta(unittest.TestCase):
    """Experimento 011: varios activos en una sola cuenta."""

    def _data(self, seeds):
        out = {}
        for k, seed in enumerate(seeds):
            bars = synthetic_bars(days=1200, seed=seed, interval_minutes=1440,
                                  start_price=1000.0 * (k + 1))
            out[f"A{k}"] = (bars, {})
        return out

    def test_single_asset_equals_trend(self):
        from cartera_conjunta import PortfolioBacktester
        from trend import TrendBacktester, TrendConfig
        bars, _ = self._data([11])["A0"]
        for risk in (1.0, 2.0):
            cfg = BacktestConfig(risk_per_trade_pct=risk)
            a = TrendBacktester(bars, TrendConfig(), cfg).run()
            b = PortfolioBacktester({"A0": (bars, {})}, TrendConfig(), cfg).run()
            key = lambda t: (t.entry_index, t.exit_index, t.direction, t.entry_price, t.exit_price,
                             t.qty, round(t.net_pnl, 9), t.exit_reason)
            self.assertGreater(len(a["trades"]), 15)
            self.assertEqual([key(t) for t in a["trades"]], [key(t) for t in b["trades"]])
            self.assertAlmostEqual(a["final_equity"], b["final_equity"], places=9)
            self.assertEqual(a["equity"], b["equity"])
            self.assertEqual(a["funding_hours"], b["funding_hours"])

    def test_two_assets_accounting_and_leverage_cap(self):
        from cartera_conjunta import PortfolioBacktester
        from trend import TrendConfig
        data = self._data([11, 12])
        cfg = BacktestConfig(risk_per_trade_pct=2.0, max_leverage=1.5)
        res = PortfolioBacktester(data, TrendConfig(), cfg).run()
        self.assertGreater(len(res["trades"]), 20)
        self.assertEqual({t.level_kind for t in res["trades"]}, {"A0", "A1"})
        net = sum(t.net_pnl for t in res["trades"])
        self.assertAlmostEqual(res["final_equity"], 100 + net, places=4)
        self.assertGreater(res["strategy_stats"].get("days_multi_open", 0), 0)
        # Con 1,5x de tope y 2 % de riesgo, alguna entrada tiene que recortarse por el total.
        self.assertGreater(res["strategy_stats"].get("capped_by_total_leverage", 0), 0)

    def test_prefix_invariance(self):
        from cartera_conjunta import PortfolioBacktester
        from trend import TrendConfig
        data = self._data([11, 12])
        full = PortfolioBacktester(data, TrendConfig(), BacktestConfig()).run()["trades"]
        n = len(data["A0"][0])
        for frac in (0.5, 0.8):
            cut = int(n * frac)
            part_data = {c: (b[:cut], f) for c, (b, f) in data.items()}
            part = PortfolioBacktester(part_data, TrendConfig(), BacktestConfig()).run()["trades"]
            key = lambda t: (t.level_kind, t.entry_index, t.exit_index, t.entry_price, round(t.net_pnl, 6))
            a = sorted(key(t) for t in full if t.exit_index < cut - 1)
            b = sorted(key(t) for t in part if t.exit_reason != "end_of_data")
            self.assertEqual(a, b, f"look-ahead en cartera al cortar en {frac}")


class Intradia(unittest.TestCase):
    """Experimento 012: ruptura de 15m a favor del régimen Turtle diario."""

    def test_daily_aggregation_complete_days_only(self):
        from intradia import daily_from_intraday
        bars = synthetic_bars(days=3, seed=1)
        daily = daily_from_intraday(bars[:-5], 15)
        self.assertEqual(len(daily), 2)                     # el 3.er día está incompleto
        d0 = bars[:96]
        self.assertEqual((daily[0].o, daily[0].c), (d0[0].o, d0[-1].c))
        self.assertEqual(daily[0].h, max(b.h for b in d0))
        self.assertEqual(daily[0].l, min(b.l for b in d0))

    def test_regime_matches_turtle_positions(self):
        from intradia import DAY_MS, daily_regime
        from trend import TrendBacktester, TrendConfig
        daily = synthetic_bars(days=1500, seed=11, interval_minutes=1440)
        reg = daily_regime(daily, TrendConfig())
        cfg = BacktestConfig(initial_equity=1e9, slippage=0.0, max_leverage=1e9)
        trades = TrendBacktester(daily, TrendConfig(), cfg).run()["trades"]
        self.assertGreater(len(trades), 15)
        held = {}
        for t in trades:
            d = 1 if t.direction == "largo" else -1
            end = t.exit_index if t.exit_reason in ("stop", "stop_gap", "end_of_data") else t.exit_index - 1
            for j in range(t.entry_index, end + 1):
                held[j] = d
        for j in range(30, len(daily)):
            self.assertEqual(reg[daily[j].t // DAY_MS][0], held.get(j, 0), f"día {j}")

    def _run(self, bars, **kw):
        from intradia import IntradayBacktester, IntradayConfig
        return IntradayBacktester(bars, IntradayConfig(**kw), BacktestConfig()).run()

    def test_rules_one_per_day_direction_and_eod_exit(self):
        from intradia import DAY_MS, daily_from_intraday, daily_regime
        from trend import TrendConfig
        bars = synthetic_bars(days=400, seed=4)
        res = self._run(bars)
        reg = daily_regime(daily_from_intraday(bars, 15), TrendConfig())
        self.assertGreater(len(res["trades"]), 30)
        days = [bars[t.entry_index].t // DAY_MS for t in res["trades"]]
        self.assertEqual(len(days), len(set(days)))
        for t in res["trades"]:
            e, x = bars[t.entry_index], bars[t.exit_index]
            self.assertEqual(e.t // DAY_MS, x.t // DAY_MS)  # nunca pasa la noche
            r, atr_d = reg[e.t // DAY_MS]
            self.assertEqual(1 if t.direction == "largo" else -1, r)
            self.assertAlmostEqual(abs(t.entry_price - t.stop), 0.5 * atr_d, delta=0.01)
            if t.exit_reason == "time":
                self.assertEqual((x.t + 15 * 60_000) % DAY_MS, 0)

    def test_prefix_invariance_and_accounting(self):
        bars = synthetic_bars(days=300, seed=8)
        for control in (False, True):
            res = self._run(bars, control=control)
            full = res["trades"]
            self.assertGreater(len(full), 20)
            self.assertAlmostEqual(res["final_equity"], 100 + sum(t.net_pnl for t in full), places=4)
            for frac in (0.5, 0.73, 0.9):
                cut = int(len(bars) * frac)
                part = self._run(bars[:cut], control=control)["trades"]
                key = lambda t: (t.entry_index, t.exit_index, t.direction, t.entry_price,
                                 t.exit_price, round(t.net_pnl, 6))
                a = [key(t) for t in full if t.exit_index < cut - 1]
                # Si la última vela del corte cierra el día, la salida por tiempo es legítima.
                b = [key(t) for t in part if t.exit_reason != "end_of_data" and t.exit_index < cut - 1]
                self.assertEqual(a, b, f"look-ahead en intradía (control={control}) al cortar en {frac}")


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
