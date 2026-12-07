"""Pruebas del bot de testnet sin red: python -m unittest test_bot -v"""

import os
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

import bot
from data import Bar

DAY = 86_400_000


class FakeBroker:
    """Exchange simulado: una posición en BTC, órdenes trigger y capital."""

    sz_decimals = 5

    def __init__(self, equity=100.0, mid=50_000.0):
        self.equity, self.px = equity, mid
        self.pos = 0.0               # tamaño con signo
        self.entry = 0.0
        self.orders: dict[int, dict] = {}
        self.next_oid = 1
        self.sent: list[tuple] = []
        self.other_positions: list[str] = []
        self.reject_stop = False
        self.fills: list[dict] = []

    def user_state(self):
        positions = [{"position": {"coin": "BTC", "szi": str(self.pos), "entryPx": str(self.entry)}}]
        positions += [{"position": {"coin": c, "szi": "1", "entryPx": "1"}} for c in self.other_positions]
        return {"assetPositions": positions, "marginSummary": {"accountValue": str(self.equity)}}

    def open_orders(self):
        return [{"coin": "BTC", "oid": oid, **o} for oid, o in self.orders.items()]

    def mid(self):
        return self.px

    def user_fills(self):
        return self.fills

    def market(self, is_buy, sz, reduce_only):
        self.sent.append(("market", is_buy, sz, reduce_only))
        signed = sz if is_buy else -sz
        if reduce_only:
            self.pos += signed
            if abs(self.pos) < 1e-12:
                self.pos = 0.0
        else:
            self.pos, self.entry = signed, self.px
        return {"status": "ok", "response": {"data": {"statuses": [
            {"filled": {"totalSz": str(sz), "avgPx": str(self.px), "oid": 99}}]}}}

    def stop(self, is_buy, sz, trigger):
        self.sent.append(("stop", is_buy, sz, trigger))
        if self.reject_stop:
            return {"status": "ok", "response": {"data": {"statuses": [{"error": "rechazado"}]}}}
        oid = self.next_oid
        self.next_oid += 1
        self.orders[oid] = {"trigger": trigger, "sz": sz, "is_buy": is_buy}
        return {"status": "ok", "response": {"data": {"statuses": [{"resting": {"oid": oid}}]}}}

    def cancel(self, oid):
        self.sent.append(("cancel", oid))
        self.orders.pop(oid, None)
        return {"status": "ok"}

    def hit_stop(self):
        """Simula que el exchange ejecuta el stop."""
        oid, o = next(iter(self.orders.items()))
        self.fills.insert(0, {"coin": "BTC", "px": str(o["trigger"]), "time": 1})
        self.pos, self.orders = 0.0, {}


def bars_with_breakout(n=60, direction=1, start=50_000.0):
    """n velas planas y una última que rompe el canal de 20 días."""
    out = []
    for k in range(n):
        c = start + (k % 3) * 100
        out.append(Bar(k * DAY, c, c + 300, c - 300, c, 1.0))
    last = start + direction * 3000
    out.append(Bar(n * DAY, start, max(start, last) + 100, min(start, last) - 100, last, 1.0))
    return out


def flat_bars(n=61, start=50_000.0):
    return [Bar(k * DAY, start, start + 300, start - 300, start + (k % 3) * 100, 1.0) for k in range(n)]


class BotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.patches = [mock.patch.object(bot, name, os.path.join(self.tmp, fname)) for name, fname in
                        (("STATE_DIR", ""), ("STATE_FILE", "estado.json"),
                         ("JOURNAL_FILE", "diario.csv"), ("STOP_FILE", "PARADA"))]
        for p in self.patches:
            p.start()
        self.clock = lambda: datetime(2026, 12, 7, 0, 5, tzinfo=timezone.utc)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp)

    def make(self, broker, bars):
        return bot.Bot(broker, bars_reader=lambda: bars, clock=self.clock)

    def test_long_entry_places_market_and_stop(self):
        b = FakeBroker()
        out = self.make(b, bars_with_breakout(direction=1)).run()
        self.assertIn("Abierta larga", out)
        kinds = [s[0] for s in b.sent]
        self.assertEqual(kinds, ["market", "stop"])
        st = bot.load_state()
        self.assertEqual(st.position, 1)
        self.assertLess(st.stop_px, b.px)
        self.assertEqual(b.sent[1][1], False)            # stop de un largo = venta
        self.assertLessEqual(st.size * b.px, 100 * bot.LIMITS.max_leverage + 1e-6)
        # Riesgo ≈ 2 % del capital (sin contar costes ni redondeo hacia abajo)
        self.assertLessEqual(st.size * (st.entry_px - st.stop_px), 2.0 + 1e-6)

    def test_same_candle_is_not_decided_twice(self):
        b = FakeBroker()
        bars = bars_with_breakout(direction=1)
        self.make(b, bars).run()
        n = len(b.sent)
        out = self.make(b, bars).run()
        self.assertIn("ya decidida", out)
        self.assertEqual(len(b.sent), n)

    def test_short_entry(self):
        b = FakeBroker()
        self.make(b, bars_with_breakout(direction=-1)).run()
        st = bot.load_state()
        self.assertEqual(st.position, -1)
        self.assertGreater(st.stop_px, b.px)

    def test_stop_hit_is_reconciled(self):
        b = FakeBroker()
        bars = bars_with_breakout(direction=1)
        self.make(b, bars).run()
        b.hit_stop()
        nxt = bars + [Bar(bars[-1].t + DAY, 50_000, 50_100, 49_900, 50_000, 1.0)]
        self.make(b, nxt).run()
        st = bot.load_state()
        self.assertEqual(st.position, 0)
        self.assertEqual(st.history[-1]["reason"], "stop")

    def test_missing_stop_is_replaced(self):
        b = FakeBroker()
        bars = bars_with_breakout(direction=1)
        self.make(b, bars).run()
        b.orders.clear()                                  # alguien canceló el stop
        nxt = bars + [Bar(bars[-1].t + DAY, 53_000, 53_100, 52_900, 53_000, 1.0)]
        self.make(b, nxt).run()
        self.assertEqual(len(b.orders), 1)
        self.assertEqual(b.sent[-1][0], "stop")

    def test_unknown_position_blocks(self):
        b = FakeBroker()
        b.pos = 0.001
        with self.assertRaises(bot.Halt):
            self.make(b, flat_bars()).run()
        self.assertTrue(os.path.exists(bot.STOP_FILE))
        self.assertIn("BLOQUEADO", self.make(b, flat_bars()).run())

    def test_other_asset_position_blocks(self):
        b = FakeBroker()
        b.other_positions = ["ETH"]
        with self.assertRaises(bot.Halt):
            self.make(b, flat_bars()).run()

    def test_rejected_stop_closes_position_and_blocks(self):
        b = FakeBroker()
        b.reject_stop = True
        with self.assertRaises(bot.Halt):
            self.make(b, bars_with_breakout(direction=1)).run()
        self.assertEqual(b.pos, 0.0)
        self.assertTrue(os.path.exists(bot.STOP_FILE))

    def test_daily_loss_blocks_before_trading(self):
        b = FakeBroker()
        st = bot.State(day="2026-12-06", day_start_equity=100.0, peak_equity=100.0)
        bot.save_state(st)
        b.equity = 93.0                                    # -7 % desde la ejecución anterior
        with self.assertRaises(bot.Halt):
            self.make(b, bars_with_breakout(direction=1)).run()
        self.assertEqual(b.sent, [])

    def test_drawdown_limit_blocks(self):
        b = FakeBroker(equity=69.0)
        bot.save_state(bot.State(day="2026-12-06", day_start_equity=70.0, peak_equity=100.0))
        with self.assertRaises(bot.Halt):
            self.make(b, flat_bars()).run()

    def test_below_min_notional_is_skipped(self):
        b = FakeBroker(equity=5.0)                         # tope 1,5x = 7,5 USD < 10
        out = self.make(b, bars_with_breakout(direction=1)).run()
        self.assertIn("descartada", out)
        self.assertEqual(b.sent, [])

    def test_virtual_capital(self):
        b = FakeBroker(equity=1000.0)                      # cuenta de testnet con 1.000 USDC
        self.make(b, bars_with_breakout(direction=1)).run()
        st = bot.load_state()
        self.assertEqual(st.equity_offset, 900.0)
        self.assertLessEqual(st.size * b.px, 100 * bot.LIMITS.max_leverage + 1e-6)
        self.assertLessEqual(st.size * (st.entry_px - st.stop_px), 2.0 + 1e-6)   # 2 % de 100
        b.equity = 1000.0 - 7.0                             # pierde 7 USD: -7 % del capital del bot
        nxt = bars_with_breakout(direction=1)
        nxt.append(Bar(nxt[-1].t + DAY, 53_000, 53_100, 52_900, 53_000, 1.0))
        with self.assertRaises(bot.Halt):
            self.make(b, nxt).run()

    def test_notional_caps(self):
        qty, notional = bot.position_size(10_000.0, 50_000.0, 100.0, 1)
        self.assertLessEqual(notional, bot.LIMITS.max_notional_usd + 1e-6)

    def test_emergency_stop(self):
        b = FakeBroker()
        self.make(b, bars_with_breakout(direction=1)).run()
        bot.emergency_stop(b)
        self.assertEqual(b.pos, 0.0)
        self.assertEqual(b.orders, {})
        self.assertTrue(os.path.exists(bot.STOP_FILE))
        self.assertEqual(bot.load_state().position, 0)

    def test_decision_matches_backtest(self):
        """El bot y el backtest usan la misma función: misma señal en las mismas velas."""
        from indicators import atr_wilder
        from trend import TrendConfig, turtle_decision
        bars = bars_with_breakout(direction=1)
        dec, atr, _ = bot.decide(bars, 0)
        ref = turtle_decision(bars, len(bars) - 1, atr_wilder(bars, 20)[-1], TrendConfig(), 0)
        self.assertEqual((dec.entry, dec.exit), (ref.entry, ref.exit))
        self.assertEqual(dec.entry, 1)


class Safety(unittest.TestCase):
    def test_testnet_only(self):
        self.assertEqual(bot.TESTNET_URL, "https://api.hyperliquid-testnet.xyz")
        with open(bot.__file__) as f:
            src = f.read()
        self.assertEqual(src.count("Exchange(wallet, TESTNET_URL"), 1)
        self.assertNotIn("Exchange(wallet, MAINNET_URL", src)

    def test_refuses_main_wallet_key(self):
        from eth_account import Account
        acct = Account.create()
        with self.assertRaises(bot.Halt):
            bot.Broker({"HL_AGENT_PRIVATE_KEY": acct.key.hex(), "HL_ACCOUNT_ADDRESS": acct.address})

    def test_refuses_missing_keys(self):
        with self.assertRaises(bot.Halt):
            bot.Broker({"HL_AGENT_PRIVATE_KEY": "", "HL_ACCOUNT_ADDRESS": ""})

    def test_rounding(self):
        self.assertEqual(bot.round_size(0.000289999, 5), 0.00028)
        self.assertEqual(bot.round_price(46_405.37, 5), 46405.0)
        self.assertEqual(bot.round_price(1.234567, 0), 1.2346)


if __name__ == "__main__":
    unittest.main()
