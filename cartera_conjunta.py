"""Cartera conjunta del Turtle S1 diario (experimento 011).

Varios perpetuos en UNA sola cuenta, con las mismas reglas, costes y orden de ejecución que
trend.py. Diferencias frente a ejecutar cada activo por separado:
- El tamaño de cada entrada se calcula sobre el capital realizado de la cuenta común.
- La suma de nocionales abiertos no puede superar max_leverage × capital.
- Las posiciones de distintos activos pueden coincidir: el riesgo simultáneo se suma.

Orden en cada día (igual que trend.py, por fases y activo a activo en orden fijo):
funding → salidas pendientes → entradas pendientes → stops → señales al cierre.

Uso:
    python cartera_conjunta.py                     # informe completo del experimento 011
    python cartera_conjunta.py --activos BTC,ETH --riesgo 1 --capital 100 --salida resultados/cc
"""

import argparse
import math
import os
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from types import SimpleNamespace

from backtest import Trade, max_drawdown, size_position, write_outputs
from config import BacktestConfig
from data import HOUR_MS, Bar, utc
from indicators import atr_wilder
from trend import TrendBacktester, TrendConfig, turtle_decision


@dataclass
class _Pos:
    direction: int
    qty: float
    entry_price: float
    entry_index: int
    stop: float
    risk_usd: float
    fees: float
    funding: float = 0.0


class PortfolioBacktester:
    def __init__(self, data: dict[str, tuple[list[Bar], dict[int, float]]], tcfg: TrendConfig,
                 bcfg: BacktestConfig):
        self.coins = list(data)
        self.data, self.tcfg, self.bcfg = data, tcfg, bcfg
        self.atr = {c: atr_wilder(data[c][0], tcfg.atr_period) for c in self.coins}

    def run(self) -> dict:
        cfg, t = self.bcfg, self.tcfg
        step = t.interval_minutes * 60_000
        index = {c: {b.t: k for k, b in enumerate(self.data[c][0])} for c in self.coins}
        times = sorted(set().union(*(index[c] for c in self.coins)))
        cash = cfg.initial_equity
        pos: dict[str, _Pos | None] = {c: None for c in self.coins}
        pend_entry = {c: 0 for c in self.coins}
        pend_atr: dict[str, float | None] = {c: None for c in self.coins}
        pend_exit = {c: False for c in self.coins}
        trades: list[Trade] = []
        curve: list[tuple[int, float]] = []
        skipped: Counter = Counter()
        stats: Counter = Counter()
        funding_hours = funding_assumed = 0
        max_risk_pct = 0.0

        def close(c: str, p: _Pos, price: float, reason: str, fee_rate: float, i: int):
            nonlocal cash
            bars = self.data[c][0]
            d = p.direction
            gross = d * p.qty * (price - p.entry_price)
            exit_fee = p.qty * price * fee_rate
            cash += gross - exit_fee
            fees = p.fees + exit_fee
            net = gross - fees - p.funding
            trades.append(Trade(
                "largo" if d == 1 else "corto", "turtle_s1", c, "canal",
                utc(bars[p.entry_index].t).isoformat(), utc(bars[i].t).isoformat(),
                p.entry_index, i, "market", round(p.entry_price, 4), round(price, 4),
                round(p.stop, 4), 0.0, p.qty, round(p.qty * p.entry_price, 4),
                round(p.risk_usd, 6), round(gross, 6), round(fees, 6), round(p.funding, 6),
                round(net, 6), round(net / p.risk_usd, 4), reason, i - p.entry_index, 0.0, 0.0))

        last_close: dict[str, float] = {}
        for ts in times:
            today = [(c, index[c][ts]) for c in self.coins if ts in index[c]]
            # 1) Funding.
            for c, i in today:
                p, bar = pos[c], self.data[c][0][i]
                if p is not None and p.entry_index < i:
                    first_hour = -(-bar.t // HOUR_MS) * HOUR_MS
                    for hour in range(first_hour, bar.t + step, HOUR_MS):
                        rate = self.data[c][1].get(hour)
                        if rate is None:
                            rate = cfg.default_hourly_funding
                            funding_assumed += 1
                        funding_hours += 1
                        payment = p.direction * p.qty * bar.o * rate
                        cash -= payment
                        p.funding += payment
            # 2) Salidas pendientes.
            for c, i in today:
                p, bar = pos[c], self.data[c][0][i]
                if pend_exit[c] and p is not None:
                    close(c, p, bar.o * (1 - p.direction * cfg.slippage), "channel", cfg.taker_fee, i)
                    pos[c] = None
            # 3) Entradas pendientes, con tope de apalancamiento sobre el total.
            for c, i in today:
                bar = self.data[c][0][i]
                if pend_entry[c] and pos[c] is None:
                    d = pend_entry[c]
                    price = bar.o * (1 + d * cfg.slippage)
                    stop = price - d * t.stop_atr * pend_atr[c]
                    used = sum(q.qty * q.entry_price for q in pos.values() if q is not None)
                    room = max(0.0, cash * cfg.max_leverage - used)
                    qty, notional, risk_usd, why = size_position(cash, price, stop, cfg)
                    if not why and notional > room:
                        stats["capped_by_total_leverage"] += 1
                        qty, notional = room / price, room
                        risk_usd = qty * (abs(price - stop) + price * cfg.taker_fee
                                          + stop * (cfg.taker_fee + cfg.slippage))
                        if notional < cfg.min_notional_usd:
                            why = "no_room_total_leverage"
                    if why:
                        skipped[why] += 1
                    else:
                        fee = notional * cfg.taker_fee
                        cash -= fee
                        pos[c] = _Pos(d, qty, price, i, stop, risk_usd, fee)
                        open_risk = sum(q.risk_usd for q in pos.values() if q is not None)
                        max_risk_pct = max(max_risk_pct, 100 * open_risk / cash)
                pend_entry[c], pend_exit[c], pend_atr[c] = 0, False, None
            # 4) Stops.
            for c, i in today:
                p, bar = pos[c], self.data[c][0][i]
                if p is None:
                    continue
                d = p.direction
                if d * (bar.o - p.stop) <= 0 and p.entry_index < i:
                    close(c, p, bar.o * (1 - d * cfg.slippage), "stop_gap", cfg.taker_fee, i)
                    pos[c] = None
                elif (bar.l <= p.stop) if d == 1 else (bar.h >= p.stop):
                    close(c, p, p.stop * (1 - d * cfg.slippage), "stop", cfg.taker_fee, i)
                    pos[c] = None
            # 5) Señales al cierre.
            for c, i in today:
                p = pos[c]
                dec = turtle_decision(self.data[c][0], i, self.atr[c][i], t, p.direction if p else 0)
                if dec.exit:
                    pend_exit[c] = True
                if dec.entry:
                    pend_entry[c], pend_atr[c] = dec.entry, self.atr[c][i]
                last_close[c] = self.data[c][0][i].c
            open_now = [q for q in pos.values() if q is not None]
            if len(open_now) >= 2:
                stats["days_multi_open"] += 1
                if len({q.direction for q in open_now}) == 1:
                    stats["days_multi_same_dir"] += 1
            stats["days"] += 1
            mtm = sum(q.direction * q.qty * (last_close[c] - q.entry_price)
                      for c, q in pos.items() if q is not None)
            curve.append((ts, cash + mtm))

        for c, p in pos.items():
            if p is not None:
                last = len(self.data[c][0]) - 1
                close(c, p, self.data[c][0][last].c * (1 - p.direction * cfg.slippage),
                      "end_of_data", cfg.taker_fee, last)
        curve[-1] = (curve[-1][0], cash)
        return {"trades": trades, "equity": curve, "strategy_stats": dict(stats),
                "skipped": dict(skipped), "funding_hours": funding_hours,
                "funding_hours_assumed": funding_assumed, "final_equity": cash,
                "max_open_risk_pct": max_risk_pct}


# ---------------------------------------------------------------- métricas

DAY = 86_400_000


def underwater_days(curve) -> int:
    peak_t, peak, worst = curve[0][0], curve[0][1], 0
    for ts, v in curve:
        if v >= peak:
            peak, peak_t = v, ts
        worst = max(worst, (ts - peak_t) // DAY)
    return worst


def yearly(curve) -> dict[str, float]:
    out, prev, last = {}, curve[0][1], {}
    for ts, v in curve:
        last[utc(ts).year] = v
    for y in sorted(last):
        out[str(y)] = round((last[y] / prev - 1) * 100, 1)
        prev = last[y]
    return out


def daily_returns(curve) -> dict[int, float]:
    return {b[0]: b[1] / a[1] - 1 for a, b in zip(curve, curve[1:]) if a[1] > 0}


def correlation(a: dict[int, float], b: dict[int, float]) -> float:
    keys = [k for k in a if k in b]
    xa, xb = [a[k] for k in keys], [b[k] for k in keys]
    ma, mb = sum(xa) / len(xa), sum(xb) / len(xb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(xa, xb))
    va, vb = sum((x - ma) ** 2 for x in xa), sum((y - mb) ** 2 for y in xb)
    return cov / math.sqrt(va * vb) if va > 0 and vb > 0 else float("nan")


def r_stats(trades) -> dict:
    c = [t for t in trades if t.exit_reason != "end_of_data"]
    if not c:
        return {"n": 0, "E": 0.0, "PF": None}
    gw = sum(t.net_pnl for t in c if t.net_pnl > 0)
    gl = -sum(t.net_pnl for t in c if t.net_pnl <= 0)
    return {"n": len(c), "E": round(sum(t.r_multiple for t in c) / len(c), 3),
            "PF": round(gw / gl, 2) if gl > 0 else None}


def summary(res: dict) -> dict:
    curve = res["equity"]
    s = r_stats(res["trades"])
    s.update({"final": round(res["final_equity"], 2),
              "ret_pct": round((res["final_equity"] / curve[0][1] - 1) * 100, 1),
              "dd_pct": round(max_drawdown(curve), 1), "underwater_d": underwater_days(curve),
              "skipped": res["skipped"], "years": yearly(curve)})
    return s


def rolling_windows(curve, years: int = 2) -> list[tuple[str, float, float]]:
    """(inicio, rendimiento %, drawdown %) de ventanas de `years` años que empiezan cada trimestre."""
    out = []
    span = int(years * 365.25) * DAY
    starts = [ts for ts in (c[0] for c in curve) if utc(ts).day == 1 and utc(ts).month in (1, 4, 7, 10)]
    for s0 in starts:
        win = [(ts, v) for ts, v in curve if s0 <= ts < s0 + span]
        if not win or win[-1][0] < s0 + span - 2 * DAY:
            continue
        out.append((utc(s0).date().isoformat(), round((win[-1][1] / win[0][1] - 1) * 100, 1),
                    round(max_drawdown(win), 1)))
    return out


# ---------------------------------------------------------------- informe 011

def load(coins: list[str], desde: str, cache: str):
    from backtest import get_data
    data = {}
    for c in coins:
        ns = SimpleNamespace(fuente="binance", interval_minutes=1440, cache=cache, coin=c,
                             symbol=f"{c}USDT", desde=desde, hasta=None, refrescar=False,
                             funding="auto", csv=None, dias_sinteticos=0, semilla=0)
        data[c] = get_data(ns)
    return data


def fmt(s: dict) -> str:
    return (f"n={s['n']:<3} E={s['E']:+.3f} PF={s['PF']} | {s['final']:>9.2f} ({s['ret_pct']:+.1f} %) "
            f"DD {s['dd_pct']} % | {s['underwater_d']} días sin máximo | descartes {s['skipped'] or '-'}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Cartera conjunta Turtle S1 diario (experimento 011)")
    ap.add_argument("--activos", default="BTC,ETH")
    ap.add_argument("--desde", default="2020-01")
    ap.add_argument("--cache", default="datos")
    ap.add_argument("--riesgo", type=float, default=None, help="solo una ejecución con este riesgo")
    ap.add_argument("--capital", type=float, default=100.0)
    ap.add_argument("--salida", default="resultados/011")
    args = ap.parse_args()
    coins = [c for c in args.activos.split(",") if c]
    data = load(coins, args.desde, args.cache)
    tcfg = TrendConfig()

    if args.riesgo is not None:
        bcfg = BacktestConfig(initial_equity=args.capital, risk_per_trade_pct=args.riesgo)
        res = PortfolioBacktester(data, tcfg, bcfg).run()
        print(fmt(summary(res)))
        write_outputs(res, {"total": summary(res)}, args.salida, {"activos": coins, "riesgo": args.riesgo})
        print(f"Ficheros en {args.salida}/ (usa python riesgo.py {args.salida} --riesgo {args.riesgo})")
        return

    print("\n=== A) CARTERA: cuenta única ===")
    results = {}
    for capital in (100.0, 1000.0):
        for label, cs, risk in (("BTC solo 2 % (bot)", ["BTC"], 2.0), ("BTC+ETH 1 %", coins, 1.0),
                                ("BTC+ETH 2 %", coins, 2.0)):
            bcfg = BacktestConfig(initial_equity=capital, risk_per_trade_pct=risk)
            res = PortfolioBacktester({c: data[c] for c in cs}, tcfg, bcfg).run()
            s = summary(res)
            results[(capital, label)] = (res, s)
            print(f"{capital:>6.0f} USDC  {label:<20} {fmt(s)}")
            if capital == 100.0 and label != "BTC solo 2 % (bot)":
                st = res["strategy_stats"]
                print(f"{'':28}días con 2 abiertas: {100 * st.get('days_multi_open', 0) / st['days']:.1f} % "
                      f"(misma dirección {100 * st.get('days_multi_same_dir', 0) / st['days']:.1f} %) | "
                      f"riesgo abierto máx {res['max_open_risk_pct']:.1f} % | "
                      f"recortes por apalancamiento total {st.get('capped_by_total_leverage', 0)}")
                write_outputs(res, {"total": s}, os.path.join(args.salida, label.replace(" ", "_").replace("%", "pct")),
                              {"activos": cs, "riesgo": risk})
    print("\nPor año (% cuenta, 100 USDC):")
    labels = ["BTC solo 2 % (bot)", "BTC+ETH 1 %", "BTC+ETH 2 %"]
    years = sorted(results[(100.0, labels[0])][1]["years"])
    print(f"  {'año':<6}" + "".join(f"{lab:>22}" for lab in labels))
    for y in years:
        print(f"  {y:<6}" + "".join(f"{results[(100.0, lab)][1]['years'].get(y, 0):>21.1f}%" for lab in labels))

    solo = {c: TrendBacktester(data[c][0], tcfg, BacktestConfig(initial_equity=1000.0), data[c][1]).run()
            for c in coins}
    if len(coins) == 2:
        rho = correlation(daily_returns(solo[coins[0]]["equity"]), daily_returns(solo[coins[1]]["equity"]))
        px = {c: daily_returns([(b.t, b.c) for b in data[c][0]]) for c in coins}
        print(f"\nCorrelación diaria estrategia {coins[0]} vs {coins[1]}: {rho:.2f} "
              f"(precios: {correlation(px[coins[0]], px[coins[1]]):.2f})")

    print("\n=== B) VENTANAS MÓVILES DE 2 AÑOS (1.000 USDC, inicio cada trimestre) ===")
    for lab in labels:
        win = rolling_windows(results[(1000.0, lab)][0]["equity"])
        pos_ = sum(r > 0 for _, r, _ in win)
        worst = min(win, key=lambda w: w[1])
        print(f"  {lab:<20} ventanas {len(win)} | con ganancia {pos_} ({100 * pos_ / len(win):.0f} %) | "
              f"peor {worst[1]:+.1f} % (desde {worst[0]}) | mediana "
              f"{sorted(r for _, r, _ in win)[len(win) // 2]:+.1f} % | peor DD {min(d for _, _, d in win):.1f} %")

    print("\n=== C) VECINDAD DE PARÁMETROS (BTC+ETH, 1 %, 1.000 USDC) ===")
    grid = []
    for stop in (2.0, 3.0):
        for entry in (10, 20, 40, 55):
            for exit_ in (5, 10, 20):
                if exit_ >= entry:
                    continue
                tc = replace(tcfg, entry_bars=entry, exit_bars=exit_, stop_atr=stop)
                s = summary(PortfolioBacktester(data, tc, BacktestConfig(initial_equity=1000.0)).run())
                grid.append(((entry, exit_, stop), s))
                mark = "  <- bot" if (entry, exit_, stop) == (20, 10, 2.0) else ""
                print(f"  entrada {entry:>2} salida {exit_:>2} stop {stop:g} ATR: n={s['n']:<4} E={s['E']:+.3f} "
                      f"PF={s['PF']} ret {s['ret_pct']:+.1f} % DD {s['dd_pct']} %{mark}")
    pos_ = sum(s["E"] > 0 for _, s in grid)
    rank = sorted((s["E"] for _, s in grid), reverse=True).index(
        next(s["E"] for k, s in grid if k == (20, 10, 2.0))) + 1
    print(f"  Combinaciones con E > 0: {pos_}/{len(grid)} ({100 * pos_ / len(grid):.0f} %) | "
          f"20/10/2 es la {rank}.ª de {len(grid)} por E")

    print("\n=== D) COSTES ESTRESADOS (BTC+ETH, 1 %, 1.000 USDC, 20/10/2) ===")
    base = BacktestConfig(initial_equity=1000.0)

    def stressed_funding(k: float):
        return {c: (data[c][0], {h: r * k for h, r in data[c][1].items()}) for c in coins}

    cases = [("base", base, data),
             ("comisiones x2", replace(base, taker_fee=base.taker_fee * 2, maker_fee=base.maker_fee * 2), data),
             ("deslizamiento x5", replace(base, slippage=base.slippage * 5), data),
             ("funding x1,5", replace(base, default_hourly_funding=base.default_hourly_funding * 1.5),
              stressed_funding(1.5)),
             ("todo junto", replace(base, taker_fee=base.taker_fee * 2, maker_fee=base.maker_fee * 2,
                                    slippage=base.slippage * 5,
                                    default_hourly_funding=base.default_hourly_funding * 1.5),
              stressed_funding(1.5))]
    for name, cfg, dd in cases:
        s = summary(PortfolioBacktester(dd, tcfg, cfg).run())
        print(f"  {name:<18} n={s['n']:<4} E={s['E']:+.3f} PF={s['PF']} ret {s['ret_pct']:+.1f} % DD {s['dd_pct']} %")


if __name__ == "__main__":
    main()
