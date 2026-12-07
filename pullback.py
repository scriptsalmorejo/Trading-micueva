"""Retroceso a la EMA rápida a favor de la tendencia de 4 h (experimento 009).

Traducción de las reglas del panel "SolPulse Perps v5.6.1" a un sistema backteable.
Todo se evalúa al cierre de la vela i con velas 0..i (el panel también usa velas cerradas).

Filtros (los del panel, sin cambiar números):
- Tendencia 4 h: EMA50 y EMA200 de cierres de 4 h ya cerrados (semilla SMA).
  Alcista = EMA50 > EMA200 y cierre[i] > EMA50; bajista en espejo. Si no, "transición": nada.
- ADX(14) del marco operativo >= 20.
- RSI(14) del marco operativo entre 38 y 65 (largos) o entre 35 y 62 (cortos).
- EMA9 > EMA21 (largos) o EMA9 < EMA21 (cortos).

Evento de entrada (lo que el panel no define; elegido por Rubén: "primer retroceso"):
- Un cruce de EMA9 sobre EMA21 "arma" un largo (bajo EMA21: un corto). Un cruce contrario
  desarma y arma la otra dirección.
- Primer retroceso = primera vela posterior al cruce cuyo mínimo toca la EMA9 (largos; en
  cortos, el máximo). Esa vela consume el armado: si al cierre se cumplen todos los filtros
  y el cierre sigue por encima de la EMA21 (debajo en cortos), hay señal; si no, se pierde.

Plan y ejecución (mismos costes que el resto del proyecto):
- Referencia = cierre de la vela de señal. Stop = ref ∓ max(1,5·ATR14, 0,3 % de ref).
  Objetivo = ref ± 2 × distancia al stop. Sin salida por tiempo (el panel no tiene).
- Entrada a mercado en la apertura de i+1 (taker + deslizamiento). Anti-FOMO del panel:
  se descarta si el precio de entrada se ha alejado > 0,35 ATR de la referencia o si el
  R:R que queda es < 1,8.
- Stop por toque (taker + desliz.; si abre más allá, a la apertura). Objetivo límite (maker).
  Si en la misma vela se tocan ambos, se asume el stop. Funding horario. Un trade a la vez.
- Tamaño por riesgo con costes (size_position), no colateral × apalancamiento como el panel.

Filtro de sesión opcional (el panel solo lo muestra como consejo): solo entradas en días
laborables 09:30-12:00 y 14:30-18:30 hora de Madrid.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from backtest import Trade, size_position
from config import BacktestConfig
from data import HOUR_MS, Bar, utc
from indicators import adx_wilder, atr_wilder, ema, higher_tf_ema, rsi_wilder

MADRID = ZoneInfo("Europe/Madrid")


@dataclass
class PullbackConfig:
    interval_minutes: int = 15
    ema_fast: int = 9
    ema_slow: int = 21
    rsi_period: int = 14
    atr_period: int = 14
    adx_period: int = 14
    adx_min: float = 20.0
    trend_tf_minutes: int = 240
    trend_fast: int = 50
    trend_slow: int = 200
    rsi_long_min: float = 38.0
    rsi_long_max: float = 65.0
    rsi_short_min: float = 35.0
    rsi_short_max: float = 62.0
    stop_atr: float = 1.5
    min_stop_pct: float = 0.003
    reward_risk: float = 2.0
    max_drift_atr: float = 0.35
    min_live_rr: float = 1.8
    session_filter: bool = False
    allow_long: bool = True
    allow_short: bool = True


def madrid_session(ms: int) -> str:
    """'eu' (09:30-12:00), 'ny' (14:30-18:30), 'fin_de_semana' u 'otra', hora de Madrid."""
    local = datetime.fromtimestamp(ms / 1000, tz=timezone.utc).astimezone(MADRID)
    if local.weekday() >= 5:
        return "fin_de_semana"
    m = local.hour * 60 + local.minute
    if 570 <= m < 720:
        return "eu"
    if 870 <= m < 1110:
        return "ny"
    return "otra"


@dataclass
class Signal:
    direction: int
    ref: float
    stop: float
    target: float
    atr: float
    adx: float


def pullback_signals(bars: list[Bar], p: PullbackConfig) -> tuple[dict[int, Signal], Counter]:
    """Señales al cierre de cada vela. Causal: el valor en i solo depende de velas 0..i."""
    closes = [b.c for b in bars]
    fast, slow = ema(closes, p.ema_fast), ema(closes, p.ema_slow)
    rsi = rsi_wilder(closes, p.rsi_period)
    atr = atr_wilder(bars, p.atr_period)
    adx = adx_wilder(bars, p.adx_period)
    t50 = higher_tf_ema(bars, p.trend_tf_minutes, p.trend_fast, p.interval_minutes)
    t200 = higher_tf_ema(bars, p.trend_tf_minutes, p.trend_slow, p.interval_minutes)
    step = p.interval_minutes * 60_000
    out: dict[int, Signal] = {}
    stats: Counter = Counter()
    armed, armed_at = 0, -1
    for i, b in enumerate(bars):
        if i == 0 or fast[i] is None or slow[i] is None or fast[i - 1] is None or slow[i - 1] is None:
            continue
        # 1) Cruces: arman (o rearman) la dirección.
        if fast[i] > slow[i] and fast[i - 1] <= slow[i - 1]:
            armed, armed_at = 1, i
            stats["cross_up"] += 1
            continue
        if fast[i] < slow[i] and fast[i - 1] >= slow[i - 1]:
            armed, armed_at = -1, i
            stats["cross_down"] += 1
            continue
        if not armed or i <= armed_at:
            continue
        d = armed
        touched = b.l <= fast[i] if d == 1 else b.h >= fast[i]
        if not touched:
            continue
        # 2) Primer retroceso: consume el armado pase lo que pase.
        armed = 0
        stats["pullbacks"] += 1
        if (d == 1 and not p.allow_long) or (d == -1 and not p.allow_short):
            continue
        if None in (rsi[i], atr[i], adx[i], t50[i], t200[i]):
            stats["no_warmup"] += 1
            continue
        if d * (b.c - slow[i]) <= 0:
            stats["closed_beyond_slow"] += 1
            continue
        regime = 1 if (t50[i] > t200[i] and b.c > t50[i]) else -1 if (t50[i] < t200[i] and b.c < t50[i]) else 0
        if regime != d:
            stats["regime_4h"] += 1
            continue
        if adx[i] < p.adx_min:
            stats["adx_low"] += 1
            continue
        lo, hi = (p.rsi_long_min, p.rsi_long_max) if d == 1 else (p.rsi_short_min, p.rsi_short_max)
        if not lo <= rsi[i] <= hi:
            stats["rsi_out"] += 1
            continue
        if p.session_filter and madrid_session(b.t + step) not in ("eu", "ny"):
            stats["session"] += 1
            continue
        dist = max(p.stop_atr * atr[i], p.min_stop_pct * b.c)
        out[i] = Signal(d, b.c, b.c - d * dist, b.c + d * p.reward_risk * dist, atr[i], adx[i])
        stats["signals"] += 1
    return out, stats


@dataclass
class _Pos:
    direction: int
    qty: float
    entry_price: float
    entry_index: int
    stop: float
    target: float
    risk_usd: float
    fees: float
    rr: float
    adx: float
    funding: float = 0.0


class PullbackBacktester:
    def __init__(self, bars: list[Bar], pcfg: PullbackConfig, bcfg: BacktestConfig,
                 funding: dict[int, float] | None = None):
        self.bars, self.pcfg, self.bcfg = bars, pcfg, bcfg
        self.funding = funding or {}

    def run(self) -> dict:
        bars, cfg, p = self.bars, self.bcfg, self.pcfg
        step = p.interval_minutes * 60_000
        signals, stats = pullback_signals(bars, p)
        cash = cfg.initial_equity
        pos: _Pos | None = None
        pending: Signal | None = None
        trades: list[Trade] = []
        curve: list[tuple[int, float]] = []
        skipped: Counter = Counter()
        funding_hours = funding_assumed = 0

        def close(q: _Pos, price: float, reason: str, fee_rate: float, i: int):
            nonlocal cash
            d = q.direction
            gross = d * q.qty * (price - q.entry_price)
            exit_fee = q.qty * price * fee_rate
            cash += gross - exit_fee
            fees = q.fees + exit_fee
            net = gross - fees - q.funding
            trades.append(Trade(
                "largo" if d == 1 else "corto", "pullback_ema", madrid_session(bars[q.entry_index].t),
                f"{p.reward_risk:g}R", utc(bars[q.entry_index].t).isoformat(), utc(bars[i].t).isoformat(),
                q.entry_index, i, "market", round(q.entry_price, 4), round(price, 4),
                round(q.stop, 4), round(q.target, 4), q.qty, round(q.qty * q.entry_price, 4),
                round(q.risk_usd, 6), round(gross, 6), round(fees, 6), round(q.funding, 6),
                round(net, 6), round(net / q.risk_usd, 4), reason, i - q.entry_index,
                round(q.rr, 3), round(q.adx, 1)))

        for i, bar in enumerate(bars):
            # 1) Funding de las horas en punto dentro de la vela.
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

            # 2) Entrada decidida al cierre anterior, en la apertura de esta vela.
            if pending is not None and pos is None:
                s, d = pending, pending.direction
                price = bar.o * (1 + d * cfg.slippage)
                risk_left, reward_left = d * (price - s.stop), d * (s.target - price)
                if risk_left <= 0:
                    skipped["opened_beyond_stop"] += 1
                elif abs(price - s.ref) / s.atr > p.max_drift_atr:
                    skipped["fomo_drift"] += 1
                elif reward_left / risk_left < p.min_live_rr:
                    skipped["fomo_rr"] += 1
                else:
                    qty, notional, risk_usd, why = size_position(cash, price, s.stop, cfg)
                    if why:
                        skipped[why] += 1
                    else:
                        fee = notional * cfg.taker_fee
                        cash -= fee
                        pos = _Pos(d, qty, price, i, s.stop, s.target, risk_usd, fee,
                                   reward_left / risk_left, s.adx)
            pending = None

            # 3) Salidas: hueco en la apertura, luego stop (prioridad) y objetivo.
            if pos is not None:
                d = pos.direction
                if pos.entry_index < i and d * (bar.o - pos.stop) <= 0:
                    close(pos, bar.o * (1 - d * cfg.slippage), "stop_gap", cfg.taker_fee, i)
                    pos = None
                elif pos.entry_index < i and d * (bar.o - pos.target) >= 0:
                    close(pos, bar.o, "target_gap", cfg.maker_fee, i)
                    pos = None
                elif (bar.l <= pos.stop) if d == 1 else (bar.h >= pos.stop):
                    close(pos, pos.stop * (1 - d * cfg.slippage), "stop", cfg.taker_fee, i)
                    pos = None
                elif (bar.h >= pos.target) if d == 1 else (bar.l <= pos.target):
                    close(pos, pos.target, "target", cfg.maker_fee, i)
                    pos = None

            # 4) Señal al cierre de i.
            if i in signals:
                if pos is None:
                    pending = signals[i]
                else:
                    skipped["signal_while_busy"] += 1

            mtm = pos.direction * pos.qty * (bar.c - pos.entry_price) if pos else 0.0
            curve.append((bar.t, cash + mtm))

        if pos is not None:
            last = len(bars) - 1
            close(pos, bars[last].c * (1 - pos.direction * cfg.slippage), "end_of_data", cfg.taker_fee, last)
            curve[-1] = (bars[last].t, cash)

        return {"trades": trades, "equity": curve, "strategy_stats": dict(stats),
                "skipped": dict(skipped), "funding_hours": funding_hours,
                "funding_hours_assumed": funding_assumed, "final_equity": cash}
