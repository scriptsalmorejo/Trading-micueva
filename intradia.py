"""Ruptura intradía de 15m a favor de la tendencia diaria (experimento 012).

Régimen diario (solo días UTC completos, construidos con las velas de 15m):
- Estado de una posición Turtle S1 (turtle_decision, 20/10, stop 2 ATR20) simulada con velas
  diarias. Al cierre del día k: si el día tocó el stop, plano; luego la decisión de canal.
  El estado resultante (incluida una entrada para la apertura siguiente) es el régimen de las
  velas de 15m del día k+1: +1 solo largos, -1 solo cortos, 0 nada.

Intradía (al cierre de la vela de 15m i, con velas 0..i):
- Entrada: cierre > máximo de las `range_bars` velas anteriores (régimen +1); cierre < mínimo
  (régimen -1). Máximo 1 entrada por día UTC; nunca en la última vela del día.
  A mercado en la apertura de i+1 (taker + deslizamiento).
- Stop: entrada ∓ `stop_daily_atr` × ATR20 diario del último día cerrado; por toque.
- Salida: stop o cierre de la última vela del día UTC (taker + deslizamiento). Sin objetivo.
- control=True: sin régimen (cualquier dirección, la primera ruptura del día).
"""

from collections import Counter
from dataclasses import dataclass

from backtest import Trade, size_position
from config import BacktestConfig
from data import HOUR_MS, Bar, utc
from indicators import atr_wilder
from trend import TrendConfig, turtle_decision

DAY_MS = 86_400_000


@dataclass
class IntradayConfig:
    interval_minutes: int = 15
    range_bars: int = 16
    stop_daily_atr: float = 0.5
    max_entries_per_day: int = 1
    control: bool = False
    allow_long: bool = True
    allow_short: bool = True


def daily_from_intraday(bars: list[Bar], interval_minutes: int) -> list[Bar]:
    """Velas diarias UTC solo de días completos (todas sus velas del marco inferior)."""
    per_day = DAY_MS // (interval_minutes * 60_000)
    groups: dict[int, list[Bar]] = {}
    for b in bars:
        groups.setdefault(b.t // DAY_MS, []).append(b)
    out = []
    for d in sorted(groups):
        g = groups[d]
        if len(g) == per_day:
            out.append(Bar(d * DAY_MS, g[0].o, max(x.h for x in g), min(x.l for x in g), g[-1].c,
                           sum(x.v for x in g)))
    return out


def daily_regime(daily: list[Bar], tcfg: TrendConfig) -> dict[int, tuple[int, float]]:
    """{día UTC siguiente: (régimen, ATR diario del día cerrado)}. Causal: el valor para el día
    D solo usa días cerrados < D."""
    atr = atr_wilder(daily, tcfg.atr_period)
    out: dict[int, tuple[int, float]] = {}
    pos, stop = 0, 0.0
    pend_dir, pend_atr = 0, None
    for k, b in enumerate(daily):
        if k and daily[k - 1].t + DAY_MS != b.t:          # hueco de días: se reinicia
            pos, pend_dir = 0, 0
        if pend_dir:
            pos, stop = pend_dir, b.o - pend_dir * tcfg.stop_atr * pend_atr
            pend_dir = 0
        if pos and ((b.l <= stop) if pos == 1 else (b.h >= stop)):
            pos = 0
        dec = turtle_decision(daily, k, atr[k], tcfg, pos)
        regime = pos
        if dec.exit:
            pos, regime = 0, 0
        if dec.entry:
            pend_dir, pend_atr, regime = dec.entry, atr[k], dec.entry
        if atr[k] is not None:
            out[b.t // DAY_MS + 1] = (regime, atr[k])
    return out


@dataclass
class _Pos:
    direction: int
    qty: float
    entry_price: float
    entry_index: int
    stop: float
    risk_usd: float
    fees: float
    regime: int
    funding: float = 0.0


class IntradayBacktester:
    def __init__(self, bars: list[Bar], icfg: IntradayConfig, bcfg: BacktestConfig,
                 funding: dict[int, float] | None = None, tcfg: TrendConfig | None = None):
        self.bars, self.icfg, self.bcfg = bars, icfg, bcfg
        self.funding = funding or {}
        self.tcfg = tcfg or TrendConfig()

    def run(self) -> dict:
        bars, cfg, p = self.bars, self.bcfg, self.icfg
        step = p.interval_minutes * 60_000
        regime = daily_regime(daily_from_intraday(bars, p.interval_minutes), self.tcfg)
        cash = cfg.initial_equity
        pos: _Pos | None = None
        pending: tuple[int, float, int] | None = None      # (dirección, ATR diario, régimen)
        entries_day: Counter = Counter()
        trades: list[Trade] = []
        curve: list[tuple[int, float]] = []
        stats: Counter = Counter()
        skipped: Counter = Counter()
        funding_hours = funding_assumed = 0

        def close(q: _Pos, price: float, reason: str, i: int):
            nonlocal cash
            d = q.direction
            gross = d * q.qty * (price - q.entry_price)
            exit_fee = q.qty * price * cfg.taker_fee
            cash += gross - exit_fee
            fees = q.fees + exit_fee
            net = gross - fees - q.funding
            kind = "control" if p.control else ("regimen_largo" if q.regime == 1 else "regimen_corto")
            trades.append(Trade(
                "largo" if d == 1 else "corto", "intradia", kind, "fin_de_dia",
                utc(bars[q.entry_index].t).isoformat(), utc(bars[i].t).isoformat(),
                q.entry_index, i, "market", round(q.entry_price, 4), round(price, 4),
                round(q.stop, 4), 0.0, q.qty, round(q.qty * q.entry_price, 4),
                round(q.risk_usd, 6), round(gross, 6), round(fees, 6), round(q.funding, 6),
                round(net, 6), round(net / q.risk_usd, 4), reason, i - q.entry_index, 0.0, 0.0))

        for i, bar in enumerate(bars):
            last_of_day = (bar.t + step) % DAY_MS == 0
            # 1) Funding.
            if pos is not None and pos.entry_index < i:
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
            # 2) Entrada pendiente (solo si sigue siendo el mismo día y no hay hueco).
            if pending is not None and pos is None:
                d, atr_d, reg = pending
                if bar.t - bars[i - 1].t != step:
                    skipped["gap_before_entry"] += 1
                else:
                    price = bar.o * (1 + d * cfg.slippage)
                    stop = price - d * p.stop_daily_atr * atr_d
                    qty, notional, risk_usd, why = size_position(cash, price, stop, cfg)
                    if why:
                        skipped[why] += 1
                    else:
                        fee = notional * cfg.taker_fee
                        cash -= fee
                        pos = _Pos(d, qty, price, i, stop, risk_usd, fee, reg)
            pending = None
            # 3) Stop (hueco en la apertura o toque) y salida al final del día.
            if pos is not None:
                d = pos.direction
                if pos.entry_index < i and d * (bar.o - pos.stop) <= 0:
                    close(pos, bar.o * (1 - d * cfg.slippage), "stop_gap", i)
                    pos = None
                elif (bar.l <= pos.stop) if d == 1 else (bar.h >= pos.stop):
                    close(pos, pos.stop * (1 - d * cfg.slippage), "stop", i)
                    pos = None
                elif last_of_day:
                    close(pos, bar.c * (1 - d * cfg.slippage), "time", i)
                    pos = None
            # 4) Señal al cierre de i.
            day = bar.t // DAY_MS
            info = regime.get(day)
            if (pos is None and not last_of_day and info is not None and i >= p.range_bars
                    and entries_day[day] < p.max_entries_per_day
                    and bars[i].t - bars[i - p.range_bars].t == p.range_bars * step):
                reg, atr_d = info
                win = bars[i - p.range_bars:i]
                up = bar.c > max(b.h for b in win)
                down = bar.c < min(b.l for b in win)
                d = 0
                if p.control:
                    d = 1 if up else -1 if down else 0
                elif reg == 1 and up:
                    d = 1
                elif reg == -1 and down:
                    d = -1
                if (d == 1 and not p.allow_long) or (d == -1 and not p.allow_short):
                    d = 0
                if d:
                    pending = (d, atr_d, reg)
                    entries_day[day] += 1
                    stats["signals"] += 1
            if info is not None and bar.t % DAY_MS == 0:
                stats[f"days_regime_{info[0]}"] += 1

            mtm = pos.direction * pos.qty * (bar.c - pos.entry_price) if pos else 0.0
            curve.append((bar.t, cash + mtm))

        if pos is not None:
            last = len(bars) - 1
            close(pos, bars[last].c * (1 - pos.direction * cfg.slippage), "end_of_data", last)
            curve[-1] = (bars[last].t, cash)

        return {"trades": trades, "equity": curve, "strategy_stats": dict(stats),
                "skipped": dict(skipped), "funding_hours": funding_hours,
                "funding_hours_assumed": funding_assumed, "final_equity": cash}
