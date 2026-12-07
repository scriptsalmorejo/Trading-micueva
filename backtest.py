"""Backtest vela a vela de la estrategia de ruptura-retesteo en perpetuos.

Modelo de ejecución (conservador):
- La señal se evalúa al cierre de la vela de confirmación. Nada se ejecuta en esa vela.
- Siguiente vela: si abre dentro de la zona (entre stop y peor entrada) -> compra/venta a
  mercado en la apertura con deslizamiento y comisión taker. Si abre más allá de la peor
  entrada -> orden límite en la peor entrada (maker) durante `max_entry_wait_bars` velas.
  Si abre más allá del stop, o toca el objetivo antes de ejecutarse, se cancela.
- Stop por toque, a mercado (taker + deslizamiento). Si la vela abre más allá del stop, se
  sale a la apertura. Objetivo con orden límite (maker).
- Si en una misma vela se tocan stop y objetivo, se asume el stop.
- En la vela en que se ejecuta una orden límite no se cuenta el objetivo (no sabemos el orden).
- Salida por tiempo tras `max_hold_bars` velas, al cierre (taker).
- Funding cada hora en punto sobre el nocional (precio de apertura de esa vela).
- Tamaño: arriesgar `risk_per_trade_pct` del capital entre entrada y stop, costes incluidos,
  con tope de apalancamiento y orden mínima de 10 USD.
"""

import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass

from config import BacktestConfig, StrategyConfig
from data import (HOUR_MS, Bar, clean_bars, download_binance_funding, download_binance_klines,
                  download_hl_candles, download_hl_funding, interval_label, load_csv, load_funding, save_csv, save_funding,
                  synthetic_bars, utc)
from strategy import Plan, Strategy


@dataclass
class Order:
    plan: Plan
    created: int
    expires: int


@dataclass
class Position:
    direction: int
    qty: float
    entry_price: float
    entry_index: int
    entry_type: str
    stop: float
    target: float
    risk_usd: float
    plan: Plan
    limit_fill: bool
    fees: float = 0.0
    funding: float = 0.0


@dataclass
class Trade:
    direction: str
    setup: str
    level_kind: str
    target_source: str
    entry_time: str
    exit_time: str
    entry_index: int
    exit_index: int
    entry_type: str
    entry_price: float
    exit_price: float
    stop: float
    target: float
    qty: float
    notional: float
    risk_usd: float
    gross_pnl: float
    fees: float
    funding: float
    net_pnl: float
    r_multiple: float
    exit_reason: str
    bars_held: int
    plan_reward_risk: float
    bias_net: float


# ---------------------------------------------------------------- piezas puras (testeables)

def simulate_entry(order: Order, bar: Bar, i: int, cfg: BacktestConfig):
    """('fill', precio, comisión, es_límite) | ('cancel', motivo) | ('wait',)"""
    p, d = order.plan, order.plan.direction
    if d * (bar.o - p.stop) <= 0:
        return ("cancel", "opened_beyond_stop")
    if d * (bar.o - p.worst_entry) <= 0:
        return ("fill", bar.o * (1 + d * cfg.slippage), cfg.taker_fee, False)
    touched = bar.l <= p.worst_entry if d == 1 else bar.h >= p.worst_entry
    if touched:
        return ("fill", p.worst_entry, cfg.maker_fee, True)
    if d * ((bar.h if d == 1 else bar.l) - p.target) >= 0:
        return ("cancel", "target_reached_before_fill")
    if i >= order.expires:
        return ("cancel", "entry_expired")
    return ("wait",)


def simulate_exit(pos: Position, bar: Bar, i: int, cfg: BacktestConfig):
    """None si sigue abierta; si no, (precio, motivo, comisión)."""
    d = pos.direction
    if pos.entry_index < i:
        if d * (bar.o - pos.stop) <= 0:
            return bar.o * (1 - d * cfg.slippage), "stop_gap", cfg.taker_fee
        if d * (bar.o - pos.target) >= 0:
            return bar.o, "target_gap", cfg.maker_fee
    hit_stop = bar.l <= pos.stop if d == 1 else bar.h >= pos.stop
    can_target = not (pos.entry_index == i and pos.limit_fill)
    hit_target = can_target and (bar.h >= pos.target if d == 1 else bar.l <= pos.target)
    if hit_stop:
        return pos.stop * (1 - d * cfg.slippage), "stop", cfg.taker_fee
    if hit_target:
        return pos.target, "target", cfg.maker_fee
    if i - pos.entry_index >= cfg.max_hold_bars:
        return bar.c * (1 - d * cfg.slippage), "time", cfg.taker_fee
    return None


def size_position(equity: float, entry: float, stop: float, cfg: BacktestConfig):
    """(cantidad, nocional, riesgo_usd, motivo_de_rechazo)"""
    dist = abs(entry - stop)
    if dist <= 0 or equity <= 0:
        return 0.0, 0.0, 0.0, "invalid_risk"
    cost_per_unit = entry * cfg.taker_fee + stop * (cfg.taker_fee + cfg.slippage)
    qty = equity * cfg.risk_per_trade_pct / 100 / (dist + cost_per_unit)
    max_notional = equity * cfg.max_leverage
    if qty * entry > max_notional:
        qty = max_notional / entry
    notional = qty * entry
    if notional < cfg.min_notional_usd:
        return 0.0, 0.0, 0.0, "below_min_notional"
    leverage = notional / equity
    liq_distance = 1 / leverage - cfg.maintenance_margin
    if dist / entry >= 0.8 * liq_distance:
        return 0.0, 0.0, 0.0, "stop_near_liquidation"
    return qty, notional, qty * (dist + cost_per_unit), None


def choose_plan(plans: list[Plan], price: float) -> Plan:
    return sorted(plans, key=lambda p: (abs(p.worst_entry - price), -p.reward_risk))[0]


# ---------------------------------------------------------------- motor

class Backtester:
    def __init__(self, bars: list[Bar], scfg: StrategyConfig, bcfg: BacktestConfig,
                 funding: dict[int, float] | None = None):
        self.bars, self.scfg, self.bcfg = bars, scfg, bcfg
        self.funding = funding or {}

    def run(self) -> dict:
        bars, cfg = self.bars, self.bcfg
        strat = Strategy(bars, self.scfg)
        cash = cfg.initial_equity
        pos: Position | None = None
        order: Order | None = None
        trades: list[Trade] = []
        curve: list[tuple[int, float]] = []
        skipped: Counter = Counter()
        funding_hours = funding_assumed = 0
        step = self.scfg.interval_minutes * 60_000

        def close(pos: Position, price: float, reason: str, fee_rate: float, i: int):
            nonlocal cash
            d = pos.direction
            gross = d * pos.qty * (price - pos.entry_price)
            exit_fee = pos.qty * price * fee_rate
            cash += gross - exit_fee
            fees = pos.fees + exit_fee
            net = gross - fees - pos.funding
            p = pos.plan
            trades.append(Trade(
                "largo" if d == 1 else "corto", p.setup, p.level_kind, p.target_source,
                utc(bars[pos.entry_index].t).isoformat(), utc(bars[i].t).isoformat(),
                pos.entry_index, i, pos.entry_type, round(pos.entry_price, 4), round(price, 4),
                round(pos.stop, 4), round(pos.target, 4), pos.qty, round(pos.qty * pos.entry_price, 4),
                round(pos.risk_usd, 6), round(gross, 6), round(fees, 6), round(pos.funding, 6),
                round(net, 6), round(net / pos.risk_usd, 4), reason, i - pos.entry_index,
                round(p.reward_risk, 3), p.bias.net))

        for i, bar in enumerate(bars):
            if pos is not None and pos.entry_index < i:
                # Cada hora en punto dentro de la vela (una en 15m/1h, cuatro en 4h).
                first_hour = -(-bar.t // HOUR_MS) * HOUR_MS
                for hour in range(first_hour, bar.t + step, HOUR_MS):
                    rate = self.funding.get(hour)
                    if rate is None:
                        rate = cfg.default_hourly_funding
                        funding_assumed += 1
                    funding_hours += 1
                    payment = pos.direction * pos.qty * bar.o * rate
                    cash -= payment
                    pos.funding += payment

            if order is not None and pos is None:
                res = simulate_entry(order, bar, i, cfg)
                if res[0] == "fill":
                    _, price, fee_rate, is_limit = res
                    qty, notional, risk_usd, why = size_position(cash, price, order.plan.stop, cfg)
                    if why:
                        skipped[why] += 1
                    else:
                        fee = notional * fee_rate
                        cash -= fee
                        pos = Position(order.plan.direction, qty, price, i,
                                       "limit" if is_limit else "market", order.plan.stop,
                                       order.plan.target, risk_usd, order.plan, is_limit, fee)
                    order = None
                elif res[0] == "cancel":
                    skipped[res[1]] += 1
                    order = None

            if pos is not None:
                ex = simulate_exit(pos, bar, i, cfg)
                if ex is not None:
                    close(pos, ex[0], ex[1], ex[2], i)
                    pos = None

            plans = strat.on_bar(i)
            if plans:
                if pos is None and order is None:
                    order = Order(choose_plan(plans, bar.c), i, i + self.scfg.max_entry_wait_bars)
                    skipped["plan_discarded_same_bar"] += len(plans) - 1
                else:
                    skipped["plan_while_busy"] += len(plans)

            mtm = pos.direction * pos.qty * (bar.c - pos.entry_price) if pos else 0.0
            curve.append((bar.t, cash + mtm))

        if pos is not None:
            last = len(bars) - 1
            close(pos, bars[last].c * (1 - pos.direction * cfg.slippage), "end_of_data", cfg.taker_fee, last)
            curve[-1] = (bars[last].t, cash)

        return {"trades": trades, "equity": curve, "strategy_stats": dict(strat.stats),
                "skipped": dict(skipped), "funding_hours": funding_hours,
                "funding_hours_assumed": funding_assumed, "final_equity": cash}


# ---------------------------------------------------------------- métricas

def max_drawdown(curve: list[tuple[int, float]]) -> float:
    peak, worst = None, 0.0
    for _, eq in curve:
        peak = eq if peak is None else max(peak, eq)
        if peak > 0:
            worst = min(worst, eq / peak - 1)
    return worst * 100


def summarize(trades: list[Trade], curve: list[tuple[int, float]], bars: list[Bar]) -> dict:
    out = {"period_from": utc(bars[0].t).isoformat(), "period_to": utc(bars[-1].t).isoformat(),
           "days": round((bars[-1].t - bars[0].t) / 86_400_000, 1),
           "buy_and_hold_pct": round((bars[-1].c / bars[0].o - 1) * 100, 2),
           "max_drawdown_pct": round(max_drawdown(curve), 2), "trades": len(trades)}
    if not trades:
        return out
    wins = [t for t in trades if t.net_pnl > 0]
    losses = [t for t in trades if t.net_pnl <= 0]
    gw, gl = sum(t.net_pnl for t in wins), -sum(t.net_pnl for t in losses)
    start_eq = curve[0][1]
    out.update({
        "net_pnl": round(sum(t.net_pnl for t in trades), 4),
        "return_pct": round((curve[-1][1] / start_eq - 1) * 100, 2) if start_eq else None,
        "gross_pnl_before_costs": round(sum(t.gross_pnl for t in trades), 4),
        "fees": round(sum(t.fees for t in trades), 4),
        "funding": round(sum(t.funding for t in trades), 4),
        "win_rate_pct": round(len(wins) / len(trades) * 100, 1),
        "avg_win": round(gw / len(wins), 4) if wins else 0,
        "avg_loss": round(-gl / len(losses), 4) if losses else 0,
        "profit_factor": round(gw / gl, 3) if gl > 0 else None,
        "expectancy_r": round(sum(t.r_multiple for t in trades) / len(trades), 3),
        "total_r": round(sum(t.r_multiple for t in trades), 2),
        "trades_per_week": round(len(trades) / max(out["days"] / 7, 1e-9), 2),
        "avg_bars_held": round(sum(t.bars_held for t in trades) / len(trades), 1),
        "exit_reasons": dict(Counter(t.exit_reason for t in trades)),
        "entry_types": dict(Counter(t.entry_type for t in trades)),
    })
    groups = {"by_direction": "direction", "by_level": "level_kind", "by_target": "target_source"}
    for name, attr in groups.items():
        table = defaultdict(list)
        for t in trades:
            table[getattr(t, attr)].append(t)
        out[name] = {k: {"trades": len(v), "net_pnl": round(sum(t.net_pnl for t in v), 4),
                         "win_rate_pct": round(sum(t.net_pnl > 0 for t in v) / len(v) * 100, 1),
                         "expectancy_r": round(sum(t.r_multiple for t in v) / len(v), 3)}
                     for k, v in sorted(table.items())}
    monthly = defaultdict(list)
    for t in trades:
        monthly[t.exit_time[:7]].append(t)
    out["monthly"] = {k: {"trades": len(v), "net_pnl": round(sum(t.net_pnl for t in v), 4),
                          "total_r": round(sum(t.r_multiple for t in v), 2)}
                      for k, v in sorted(monthly.items())}
    return out


def split_summary(result: dict, bars: list[Bar], fraction: float) -> dict:
    cut = int(len(bars) * fraction)
    cut_t = bars[cut].t
    parts = {}
    for name, sel_bars, pred in (("in_sample", bars[:cut], lambda t: t.entry_index < cut),
                                 ("out_of_sample", bars[cut:], lambda t: t.entry_index >= cut)):
        curve = [(t, e) for t, e in result["equity"] if (t < cut_t) == (name == "in_sample")]
        parts[name] = summarize([t for t in result["trades"] if pred(t)], curve, sel_bars)
    return parts


# ---------------------------------------------------------------- informe

def print_report(title: str, s: dict) -> None:
    print(f"\n=== {title} ===")
    print(f"Periodo: {s['period_from'][:16]} -> {s['period_to'][:16]} ({s['days']} días)")
    print(f"Buy & hold: {s['buy_and_hold_pct']} %")
    print(f"Operaciones: {s['trades']}")
    if not s["trades"]:
        return
    pf = s["profit_factor"]
    print(f"Resultado neto: {s['net_pnl']:.2f} USD ({s['return_pct']} %) | Máx. drawdown: {s['max_drawdown_pct']} %")
    print(f"Antes de costes: {s['gross_pnl_before_costs']:.2f} | Comisiones: {s['fees']:.2f} | Funding: {s['funding']:.2f}")
    print(f"Acierto: {s['win_rate_pct']} % | Profit factor: {pf if pf is not None else '-'} | "
          f"Esperanza: {s['expectancy_r']} R/op | Total: {s['total_r']} R")
    print(f"Operaciones/semana: {s['trades_per_week']} | Velas en posición (media): {s['avg_bars_held']}")
    print(f"Salidas: {s['exit_reasons']}")
    for name, label in (("by_direction", "Por dirección"), ("by_level", "Por nivel"), ("by_target", "Por objetivo")):
        print(label + ":")
        for k, v in s[name].items():
            print(f"  {k:<16} n={v['trades']:<4} neto={v['net_pnl']:>9.2f}  acierto={v['win_rate_pct']:>5} %  E={v['expectancy_r']:>6} R")


def write_outputs(result: dict, summary: dict, outdir: str, config: dict) -> None:
    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "operaciones.csv"), "w", newline="") as f:
        fields = list(Trade.__dataclass_fields__)
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for t in result["trades"]:
            w.writerow(asdict(t))
    with open(os.path.join(outdir, "equity.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["time_utc", "equity"])
        for t, e in result["equity"]:
            w.writerow([utc(t).isoformat(), round(e, 4)])
    payload = {"summary": summary, "strategy_stats": result["strategy_stats"],
               "skipped": result["skipped"], "funding_hours": result["funding_hours"],
               "funding_hours_assumed": result["funding_hours_assumed"], "config": config}
    with open(os.path.join(outdir, "resumen.json"), "w") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------- CLI

def merge_bars(old: list[Bar], new: list[Bar]) -> list[Bar]:
    rows = {b.t: b for b in old}
    rows.update({b.t: b for b in new})
    return [rows[t] for t in sorted(rows)]


def get_data(args) -> tuple[list[Bar], dict[int, float]]:
    os.makedirs(args.cache, exist_ok=True)
    interval = args.interval_minutes
    iv = interval_label(interval)
    if args.fuente == "sintetico":
        bars = synthetic_bars(days=args.dias_sinteticos, seed=args.semilla, interval_minutes=interval)
    elif args.fuente == "csv":
        bars = load_csv(args.csv)
    elif args.fuente == "hyperliquid":
        path = os.path.join(args.cache, f"hl_{args.coin}_{iv}.csv")
        old = load_csv(path) if os.path.exists(path) else []
        print(f"Descargando velas {iv} de {args.coin} en Hyperliquid...")
        bars = merge_bars(old, download_hl_candles(args.coin, interval))
        save_csv(bars, path)
        print(f"  Guardadas en {path} (se acumulan entre ejecuciones)")
    else:
        hasta = args.hasta or "actual"
        path = os.path.join(args.cache, f"binance_{args.symbol}_{iv}_{args.desde}_{hasta}.csv")
        if os.path.exists(path) and not args.refrescar:
            bars = load_csv(path)
        else:
            print(f"Descargando {args.symbol} {iv} de data.binance.vision desde {args.desde}...")
            bars = download_binance_klines(args.symbol, interval, args.desde, args.hasta)
            save_csv(bars, path)
    bars, report = clean_bars(bars, interval)
    print(f"Datos: {report}")
    if len(bars) < 500:
        sys.exit("Muy pocas velas para un backtest útil.")

    funding: dict[int, float] = {}
    if args.funding == "fijo" or args.fuente in ("sintetico", "csv") and args.funding == "auto":
        print(f"Funding: fijo {BacktestConfig().default_hourly_funding * 100:.5f} %/h")
        return bars, funding
    fpath = os.path.join(args.cache, f"hl_funding_{args.coin}.csv")
    cached = load_funding(fpath) if os.path.exists(fpath) else {}
    # Marca con el inicio ya pedido: Hyperliquid no tiene funding anterior a su lanzamiento,
    # así que min(cached) puede ser posterior a bars[0] aunque ya se pidió todo.
    mark = fpath + ".desde"
    asked_from = int(open(mark).read()) if os.path.exists(mark) and cached else None
    start = bars[0].t
    if cached and (min(cached) <= bars[0].t or (asked_from is not None and asked_from <= bars[0].t)):
        start = max(bars[0].t, max(cached) + 1)
    try:
        print(f"Descargando funding horario de {args.coin} en Hyperliquid...")
        cached.update(download_hl_funding(args.coin, start, bars[-1].t + HOUR_MS))
        save_funding(cached, fpath)
        if start == bars[0].t or asked_from is None:
            with open(mark, "w") as f:
                f.write(str(min(start, asked_from) if asked_from is not None else start))
    except RuntimeError as error:
        print(f"  No se pudo descargar ({error}); se usará la tasa fija donde falte.")
    funding = cached
    hl_hours = sum(1 for t in funding if bars[0].t <= t <= bars[-1].t)
    if args.fuente == "binance":
        # Donde Hyperliquid no tiene histórico (antes de 2023), funding real de Binance.
        bpath = os.path.join(args.cache, f"binance_funding_{args.symbol}_{args.desde}.csv")
        if os.path.exists(bpath) and not args.refrescar:
            bfund = load_funding(bpath)
        else:
            print(f"Descargando funding de {args.symbol} en data.binance.vision...")
            bfund = download_binance_funding(args.symbol, args.desde, args.hasta)
            save_funding(bfund, bpath)
        added = 0
        for t, rate in bfund.items():
            if t not in funding:
                funding[t] = rate
                added += 1
        funding = dict(funding)
        print(f"  Funding: {hl_hours} h de Hyperliquid, {added} h de Binance para completar")
    return bars, funding


def main() -> None:
    ap = argparse.ArgumentParser(description="Backtest ruptura-retesteo para perpetuos (15m, 1h o 4h)")
    ap.add_argument("--fuente", choices=["hyperliquid", "binance", "csv", "sintetico"], default="hyperliquid")
    ap.add_argument("--intervalo", choices=["15m", "1h", "4h", "1d"], default="15m")
    ap.add_argument("--estrategia", choices=["ruptura", "tendencia", "retroceso", "intradia"], default="ruptura",
                    help="ruptura = backtest original; tendencia = Turtle System 1 (experimento 005); "
                         "retroceso = primer retroceso a EMA9 a favor de 4 h (experimento 009); "
                         "intradia = ruptura de 15m a favor del Turtle diario (experimento 012)")
    ap.add_argument("--coin", default="BTC", help="activo en Hyperliquid (velas y funding)")
    ap.add_argument("--symbol", default="BTCUSDT", help="par en Binance")
    ap.add_argument("--desde", default="2024-01", help="mes inicial Binance YYYY-MM")
    ap.add_argument("--hasta", default=None, help="mes final Binance YYYY-MM (por defecto, el actual)")
    ap.add_argument("--csv", help="ruta de un CSV propio")
    ap.add_argument("--funding", choices=["auto", "hyperliquid", "fijo"], default="auto")
    ap.add_argument("--capital", type=float, default=100.0)
    ap.add_argument("--riesgo", type=float, default=1.0, help="%% del capital arriesgado por operación")
    ap.add_argument("--apalancamiento", type=float, default=5.0, help="apalancamiento máximo")
    ap.add_argument("--solo-largos", action="store_true")
    ap.add_argument("--solo-cortos", action="store_true")
    ap.add_argument("--sin-filtro-sesgo", action="store_true")
    ap.add_argument("--filtro-tendencia-4h", action="store_true",
                    help="solo a favor de la EMA50 de 4 h (experimento 001)")
    ap.add_argument("--filtro-volatilidad", action="store_true",
                    help="solo con ATR%% >= su mediana de 30 días (experimento 001)")
    ap.add_argument("--ruptura-atr", type=float, default=None,
                    help="margen de cierre exigido en la ruptura, en ATR (experimento 002)")
    ap.add_argument("--volumen-ruptura", type=float, default=0.0,
                    help="volumen mínimo de la vela de ruptura frente a su franja (experimento 002)")
    ap.add_argument("--excluir-niveles", default="",
                    help="tipos de nivel sin setups, separados por comas (p. ej. pivot_low)")
    ap.add_argument("--modo", choices=["ruptura", "fallo"], default="ruptura",
                    help="ruptura = original; fallo = en contra de la ruptura fallida (experimento 003)")
    ap.add_argument("--filtro-sesion", action="store_true",
                    help="retroceso: solo entradas 09:30-12:00 y 14:30-18:30 de Madrid, laborables")
    ap.add_argument("--control", action="store_true",
                    help="intradia: sin filtro de régimen diario (prueba de control 012b)")
    ap.add_argument("--solo-in-sample", action="store_true",
                    help="corta los datos en --split y no calcula el out-of-sample")
    ap.add_argument("--split", type=float, default=0.7, help="fracción in-sample (0 = sin división)")
    ap.add_argument("--salida", default="resultados")
    ap.add_argument("--cache", default="datos")
    ap.add_argument("--refrescar", action="store_true")
    ap.add_argument("--dias-sinteticos", type=int, default=90)
    ap.add_argument("--semilla", type=int, default=7)
    args = ap.parse_args()
    args.interval_minutes = {"15m": 15, "1h": 60, "4h": 240, "1d": 1440}[args.intervalo]
    if args.fuente == "csv" and not args.csv:
        ap.error("--fuente csv necesita --csv RUTA")

    scfg = StrategyConfig(interval_minutes=args.interval_minutes,
                          # el VWAP no se opera en su primera hora, sea cual sea el intervalo
                          vwap_min_bars_in_day=max(1, 60 // args.interval_minutes),
                          mode="fade" if args.modo == "fallo" else "breakout",
                          allow_long=not args.solo_cortos, allow_short=not args.solo_largos,
                          use_bias_filter=not args.sin_filtro_sesgo,
                          use_regime_trend=args.filtro_tendencia_4h,
                          use_regime_vol=args.filtro_volatilidad,
                          breakout_buffer_atr=args.ruptura_atr,
                          breakout_min_rel_volume=args.volumen_ruptura,
                          exclude_setup_levels=tuple(x for x in args.excluir_niveles.split(",") if x))
    bcfg = BacktestConfig(initial_equity=args.capital, risk_per_trade_pct=args.riesgo,
                          max_leverage=args.apalancamiento)
    bars, funding = get_data(args)
    if args.solo_in_sample:
        if not 0 < args.split < 1:
            ap.error("--solo-in-sample necesita 0 < --split < 1")
        bars = bars[:int(len(bars) * args.split)]
        print(f"SOLO IN-SAMPLE: {len(bars)} velas hasta {utc(bars[-1].t).isoformat()}")
        args.split = 0
    if args.estrategia == "tendencia":
        from trend import TrendBacktester, TrendConfig
        tcfg = TrendConfig(interval_minutes=args.interval_minutes, allow_long=not args.solo_cortos,
                           allow_short=not args.solo_largos)
        result = TrendBacktester(bars, tcfg, bcfg, funding).run()
        scfg = tcfg
    elif args.estrategia == "retroceso":
        from pullback import PullbackBacktester, PullbackConfig
        pcfg = PullbackConfig(interval_minutes=args.interval_minutes, session_filter=args.filtro_sesion,
                              allow_long=not args.solo_cortos, allow_short=not args.solo_largos)
        result = PullbackBacktester(bars, pcfg, bcfg, funding).run()
        scfg = pcfg
    elif args.estrategia == "intradia":
        from intradia import IntradayBacktester, IntradayConfig
        icfg = IntradayConfig(interval_minutes=args.interval_minutes, control=args.control,
                              allow_long=not args.solo_cortos, allow_short=not args.solo_largos)
        result = IntradayBacktester(bars, icfg, bcfg, funding).run()
        scfg = icfg
    else:
        result = Backtester(bars, scfg, bcfg, funding).run()
    summary = {"total": summarize(result["trades"], result["equity"], bars)}
    print_report("TOTAL", summary["total"])
    if 0 < args.split < 1:
        summary.update(split_summary(result, bars, args.split))
        print_report(f"IN-SAMPLE (primer {int(args.split * 100)} %)", summary["in_sample"])
        print_report("OUT-OF-SAMPLE", summary["out_of_sample"])
    print(f"\nSetups: {result['strategy_stats']}")
    print(f"Descartes de ejecución: {result['skipped']}")
    print(f"Horas de funding: {result['funding_hours']} (con tasa supuesta: {result['funding_hours_assumed']})")
    config = {"strategy": asdict(scfg), "backtest": asdict(bcfg), "args": vars(args)}
    write_outputs(result, summary, args.salida, config)
    print(f"\nFicheros en {args.salida}/: operaciones.csv, equity.csv, resumen.json")


if __name__ == "__main__":
    main()
