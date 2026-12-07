"""Perfil de riesgo de una cuenta a partir de las salidas de backtest.py.

Lee operaciones.csv y equity.csv de una carpeta de resultados y muestra:
- resultado por año y drawdown máximo, con su duración y la recuperación;
- rachas de pérdidas, tamaño y apalancamiento de las operaciones;
- Monte Carlo: remuestrea las operaciones cerradas (con reemplazo, riesgo fijo en % del
  capital) para ver qué drawdowns y resultados caben con la misma ventaja.

Uso: python riesgo.py resultados/btc100 [--riesgo 1.0] [--simulaciones 10000]
"""

import argparse
import csv
import os
import random
from collections import defaultdict
from datetime import datetime


def load(folder: str):
    with open(os.path.join(folder, "operaciones.csv")) as f:
        trades = list(csv.DictReader(f))
    with open(os.path.join(folder, "equity.csv")) as f:
        curve = [(r["time_utc"], float(r["equity"])) for r in csv.DictReader(f)]
    return trades, curve


def drawdown_episodes(curve):
    """Lista de (profundidad %, inicio, fondo, recuperación o None)."""
    out, peak_v, peak_t, trough_v, trough_t = [], curve[0][1], curve[0][0], None, None
    for t, v in curve:
        if v >= peak_v:
            if trough_v is not None:
                out.append((trough_v / peak_v - 1, peak_t, trough_t, t))
            peak_v, peak_t, trough_v, trough_t = v, t, None, None
        elif trough_v is None or v < trough_v:
            trough_v, trough_t = v, t
    if trough_v is not None:
        out.append((trough_v / peak_v - 1, peak_t, trough_t, None))
    return sorted(out)


def days(a: str, b: str) -> int:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).days


def longest_streak(rs: list[float]) -> int:
    best = cur = 0
    for r in rs:
        cur = cur + 1 if r <= 0 else 0
        best = max(best, cur)
    return best


def monte_carlo(rs: list[float], n_trades: int, risk_pct: float, sims: int, seed: int = 1):
    """Drawdown máximo y resultado final de `n_trades` operaciones remuestreadas,
    arriesgando `risk_pct` % del capital en cada una (R ya incluye costes)."""
    rng = random.Random(seed)
    dds, finals = [], []
    for _ in range(sims):
        eq = peak = 1.0
        worst = 0.0
        for _ in range(n_trades):
            eq *= 1 + risk_pct / 100 * rng.choice(rs)
            peak = max(peak, eq)
            worst = min(worst, eq / peak - 1)
        dds.append(worst * 100)
        finals.append((eq - 1) * 100)
    dds.sort()
    finals.sort()
    pct = lambda xs, p: xs[min(len(xs) - 1, int(p / 100 * len(xs)))]
    return {"dd_mediana": pct(dds, 50), "dd_p5": pct(dds, 5), "dd_p1": pct(dds, 1),
            "res_mediana": pct(finals, 50), "res_p5": pct(finals, 5),
            "prob_perdida": sum(x < 0 for x in finals) / sims * 100}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("carpeta")
    ap.add_argument("--riesgo", type=float, default=1.0, help="%% del capital por operación (Monte Carlo)")
    ap.add_argument("--simulaciones", type=int, default=10000)
    args = ap.parse_args()
    trades, curve = load(args.carpeta)
    closed = [t for t in trades if t["exit_reason"] != "end_of_data"]
    open_ = [t for t in trades if t["exit_reason"] == "end_of_data"]
    rs = [float(t["r_multiple"]) for t in closed]

    print(f"Capital inicial {curve[0][1]:.2f} -> final {curve[-1][1]:.2f} "
          f"({(curve[-1][1] / curve[0][1] - 1) * 100:+.1f} %)")
    print(f"Operaciones cerradas: {len(closed)} | abiertas al final: "
          f"{[(t['direction'], t['entry_time'][:10], float(t['r_multiple'])) for t in open_]}")

    print("\nPor año (cuenta):")
    by_year = defaultdict(list)
    for t, v in curve:
        by_year[t[:4]].append(v)
    prev = curve[0][1]
    for y in sorted(by_year):
        end = by_year[y][-1]
        ops = [float(t["r_multiple"]) for t in closed if t["exit_time"][:4] == y]
        print(f"  {y}: {(end / prev - 1) * 100:+6.1f} %  ({len(ops)} ops, {sum(ops):+.1f} R)")
        prev = end

    eps = drawdown_episodes(curve)
    print("\nPeores drawdowns (cuenta, con posición valorada a mercado):")
    for depth, start, bottom, rec in eps[:3]:
        rec_txt = f"recuperado {rec[:10]} ({days(start, rec)} días)" if rec else "sin recuperar"
        print(f"  {depth * 100:6.1f} %  pico {start[:10]}  fondo {bottom[:10]}  {rec_txt}")
    longest = max(eps, key=lambda e: days(e[1], e[3] or curve[-1][0]))
    print(f"Mayor tiempo sin nuevo máximo: {days(longest[1], longest[3] or curve[-1][0])} días "
          f"(desde {longest[1][:10]})")

    print(f"\nRacha máxima de pérdidas seguidas: {longest_streak(rs)}")
    notional = [float(t["notional"]) for t in closed]
    risk = [float(t["risk_usd"]) for t in closed]
    print(f"Nocional por operación: mín {min(notional):.1f} / mediana {sorted(notional)[len(notional) // 2]:.1f} "
          f"/ máx {max(notional):.1f} USD")
    print(f"Riesgo por operación: mediana {sorted(risk)[len(risk) // 2]:.2f} USD | "
          f"mayor ganancia {max(float(t['net_pnl']) for t in closed):.2f} USD | "
          f"mayor pérdida {min(float(t['net_pnl']) for t in closed):.2f} USD")
    top = sorted(rs, reverse=True)
    print(f"R total {sum(rs):.1f} | sin la mejor: {sum(rs) - top[0]:.1f} | sin las 3 mejores: {sum(top[3:]):.1f}")

    n_year = round(len(closed) / (days(curve[0][0], curve[-1][0]) / 365.25))
    print(f"\nMonte Carlo ({args.simulaciones} simulaciones, remuestreo de {len(rs)} ops cerradas, "
          f"riesgo {args.riesgo} %):")
    for horizon, label in ((n_year, "1 año"), (n_year * 3, "3 años")):
        mc = monte_carlo(rs, horizon, args.riesgo, args.simulaciones)
        print(f"  {label} (~{horizon} ops): resultado mediano {mc['res_mediana']:+.1f} % | "
              f"5 % peor {mc['res_p5']:+.1f} % | prob. de perder {mc['prob_perdida']:.0f} % | "
              f"DD mediano {mc['dd_mediana']:.1f} % | DD 5 % peor {mc['dd_p5']:.1f} % | "
              f"DD 1 % peor {mc['dd_p1']:.1f} %")
    sin_top = top[3:]
    mc = monte_carlo(sin_top, n_year * 3, args.riesgo, args.simulaciones)
    print(f"  3 años SIN las 3 mejores operaciones: resultado mediano {mc['res_mediana']:+.1f} % | "
          f"prob. de perder {mc['prob_perdida']:.0f} % | DD 5 % peor {mc['dd_p5']:.1f} %")


if __name__ == "__main__":
    main()
