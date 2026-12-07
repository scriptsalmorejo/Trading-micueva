"""Validación multiactivo de la estrategia de tendencia (experimento 006).

Ejecuta trend.py con la MISMA configuración en varios perpetuos, cada uno con su propio
capital simulado, y agrega las operaciones en R:
- por activo, por año (de salida), por dirección;
- concentración (peso de las mejores operaciones);
- viabilidad con el capital real (por defecto 100 USDC): entradas descartadas por la orden mínima.

Uso:
    python cartera.py                         # 8 activos nuevos + BTC y ETH de referencia
    python cartera.py --activos BTC,ETH --capital 1000
"""

import argparse
import json
import os
from collections import defaultdict
from types import SimpleNamespace

from backtest import get_data, max_drawdown
from config import BacktestConfig
from data import BINANCE_VISION, _get_bytes
from trend import TrendBacktester, TrendConfig

NUEVOS = ["SOL", "XRP", "BNB", "DOGE", "ADA", "LINK", "AVAX", "LTC"]
REFERENCIA = ["BTC", "ETH"]


def first_month(symbol: str, desde: str, interval: str = "1d") -> str | None:
    """Primer mes con fichero mensual de klines en Binance desde `desde`."""
    y, m = map(int, desde.split("-"))
    for _ in range(36):
        url = f"{BINANCE_VISION}/monthly/klines/{symbol}/{interval}/{symbol}-{interval}-{y}-{m:02d}.zip"
        if _get_bytes(url) is not None:
            return f"{y}-{m:02d}"
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return None


def stats(trades: list) -> dict:
    n = len(trades)
    if not n:
        return {"n": 0}
    r = [t.r_multiple for t in trades]
    gw = sum(t.net_pnl for t in trades if t.net_pnl > 0)
    gl = -sum(t.net_pnl for t in trades if t.net_pnl <= 0)
    gross_r = [t.gross_pnl / t.risk_usd for t in trades]
    top = sorted(r, reverse=True)
    k = max(1, round(0.05 * n))
    return {"n": n, "E": round(sum(r) / n, 3), "E_bruto": round(sum(gross_r) / n, 3),
            "PF": round(gw / gl, 2) if gl > 0 else None,
            "acierto": round(100 * sum(x > 0 for x in r) / n, 1), "total_R": round(sum(r), 1),
            "sin_top5pct_R": round(sum(r) - sum(top[:k]), 1), "top5pct_n": k}


def run_asset(coin: str, args) -> dict:
    symbol = f"{coin}USDT"
    desde = first_month(symbol, args.desde)
    if desde is None:
        return {"coin": coin, "error": "sin datos en Binance"}
    ns = SimpleNamespace(fuente="binance", interval_minutes=1440, cache=args.cache, coin=coin,
                         symbol=symbol, desde=desde, hasta=None, refrescar=False, funding="auto",
                         csv=None, dias_sinteticos=0, semilla=0)
    bars, funding = get_data(ns)
    out = {"coin": coin, "desde": desde, "bars": len(bars),
           "buy_and_hold_pct": round((bars[-1].c / bars[0].o - 1) * 100, 1)}
    for label, capital in (("medida", args.capital), ("real", args.capital_real)):
        bcfg = BacktestConfig(initial_equity=capital)
        res = TrendBacktester(bars, TrendConfig(), bcfg, funding).run()
        out[label] = {"capital": capital, "trades": res["trades"], "skipped": res["skipped"],
                      "max_drawdown_pct": round(max_drawdown(res["equity"]), 1),
                      "final_equity": round(res["final_equity"], 2),
                      "entry_signals": res["strategy_stats"].get("entry_signals", 0)}
    return out


def report(title: str, results: list[dict]) -> dict:
    print(f"\n=== {title} ===")
    closed, open_ = [], []
    print(f"{'activo':<6} {'desde':<8} {'B&H %':>8} {'n':>4} {'E':>7} {'E bruto':>8} {'PF':>5} "
          f"{'DD %':>6} {'abiertas':>8} {'100 USDC: ops / descartes':>27}")
    per_asset = {}
    for r in results:
        if "error" in r:
            print(f"{r['coin']:<6} {r['error']}")
            continue
        tr = r["medida"]["trades"]
        c = [t for t in tr if t.exit_reason != "end_of_data"]
        o = [t for t in tr if t.exit_reason == "end_of_data"]
        closed += [(r["coin"], t) for t in c]
        open_ += [(r["coin"], t) for t in o]
        s = stats(c)
        per_asset[r["coin"]] = s
        real = r["real"]
        print(f"{r['coin']:<6} {r['desde']:<8} {r['buy_and_hold_pct']:>8} {s['n']:>4} {s.get('E', '-'):>7} "
              f"{s.get('E_bruto', '-'):>8} {str(s.get('PF', '-')):>5} {r['medida']['max_drawdown_pct']:>6} "
              f"{', '.join(f'{t.r_multiple:+.1f}R' for t in o) or '-':>8} "
              f"{len(real['trades']):>13} / {real['skipped'].get('below_min_notional', 0):<5}")
    trades = [t for _, t in closed]
    total = stats(trades)
    print(f"\nAGREGADO (solo cerradas): {total}")
    if open_:
        print(f"Abiertas al final (no cuentan): {[(c, round(t.r_multiple, 2)) for c, t in open_]}")
    by_dir = defaultdict(list)
    by_year = defaultdict(list)
    for _, t in closed:
        by_dir[t.direction].append(t)
        by_year[t.exit_time[:4]].append(t)
    print("Por dirección: " + " | ".join(f"{k} {stats(v)['n']} ops E={stats(v)['E']}"
                                          for k, v in sorted(by_dir.items())))
    print("Por año:")
    years = {}
    for y in sorted(by_year):
        s = stats(by_year[y])
        years[y] = s
        assets_pos = sum(1 for coin in per_asset
                         if sum(t.r_multiple for c, t in closed if c == coin and t.exit_time[:4] == y) > 0)
        print(f"  {y}: n={s['n']:<4} E={s['E']:>7} PF={str(s['PF']):>5}  activos positivos={assets_pos}")
    half = len(trades) // 2
    ordered = sorted(trades, key=lambda t: t.exit_time)
    halves = [stats(ordered[:half]), stats(ordered[half:])]
    print(f"Mitades (por fecha de salida): {halves[0].get('E')} / {halves[1].get('E')}")
    pos_assets = sum(1 for s in per_asset.values() if s.get("E", 0) > 0)
    print(f"Activos con E > 0: {pos_assets}/{len(per_asset)} | "
          f"años con E > 0: {sum(1 for s in years.values() if s['E'] > 0)}/{len(years)}")
    return {"total": total, "per_asset": per_asset, "by_year": years,
            "by_direction": {k: stats(v) for k, v in by_dir.items()}, "halves": halves,
            "open_at_end": [(c, t.r_multiple) for c, t in open_]}


def main() -> None:
    ap = argparse.ArgumentParser(description="Validación multiactivo de trend.py")
    ap.add_argument("--activos", default=",".join(NUEVOS))
    ap.add_argument("--referencia", default=",".join(REFERENCIA))
    ap.add_argument("--desde", default="2020-01")
    ap.add_argument("--capital", type=float, default=1000.0, help="capital simulado para medir la ventaja")
    ap.add_argument("--capital-real", type=float, default=100.0, help="capital para medir viabilidad")
    ap.add_argument("--cache", default="datos")
    ap.add_argument("--salida", default="resultados/cartera")
    args = ap.parse_args()

    groups = {"NUEVOS (deciden)": [c for c in args.activos.split(",") if c],
              "REFERENCIA (ya vistos)": [c for c in args.referencia.split(",") if c]}
    summary = {}
    os.makedirs(args.salida, exist_ok=True)
    for title, coins in groups.items():
        if not coins:
            continue
        results = []
        for coin in coins:
            print(f"\n--- {coin} ---")
            results.append(run_asset(coin, args))
        summary[title] = report(title, results)
        with open(os.path.join(args.salida, "operaciones.csv"), "a" if summary and len(summary) > 1 else "w") as f:
            if len(summary) == 1:
                f.write("grupo,activo,direction,entry_time,exit_time,exit_reason,r_multiple,net_pnl,funding,fees\n")
            for r in results:
                for t in r.get("medida", {}).get("trades", []):
                    f.write(f"{title.split()[0]},{r['coin']},{t.direction},{t.entry_time},{t.exit_time},"
                            f"{t.exit_reason},{t.r_multiple},{t.net_pnl},{t.funding},{t.fees}\n")
    with open(os.path.join(args.salida, "resumen.json"), "w") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False, default=str)
    print(f"\nFicheros en {args.salida}/: operaciones.csv, resumen.json")


if __name__ == "__main__":
    main()
