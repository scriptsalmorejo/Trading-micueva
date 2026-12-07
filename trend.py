"""Seguimiento de tendencia tipo Turtle System 1 (experimento 005).

Reglas (largos; cortos en espejo), evaluadas al cierre de la vela i con velas 0..i:
- Entrada: cierre[i] > máximo de los `entry_bars` anteriores (i-entry_bars .. i-1).
- Stop inicial: entrada - `stop_atr` · ATR(i) (Wilder, `atr_period`).
- Salida: cierre[i] < mínimo de los `exit_bars` anteriores.
- Sin objetivo, sin límite de tiempo, sin piramidar.

Ejecución (mismos costes que backtest.py):
- Señales al cierre de i; órdenes a mercado en la apertura de i+1 (taker + deslizamiento).
- Stop por toque (taker + deslizamiento); si la vela abre más allá, sale a la apertura.
- Si en la misma apertura hay salida por canal y señal contraria, se cierra y se gira.
- Funding cada hora en punto dentro de la vela; tamaño por riesgo con costes incluidos.
"""

from collections import Counter
from dataclasses import dataclass

from backtest import Trade, size_position
from config import BacktestConfig
from data import HOUR_MS, Bar, utc
from indicators import atr_wilder


@dataclass
class TrendConfig:
    interval_minutes: int = 1440
    entry_bars: int = 20
    exit_bars: int = 10
    atr_period: int = 20
    stop_atr: float = 2.0
    allow_long: bool = True
    allow_short: bool = True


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


class TrendBacktester:
    def __init__(self, bars: list[Bar], tcfg: TrendConfig, bcfg: BacktestConfig,
                 funding: dict[int, float] | None = None):
        self.bars, self.tcfg, self.bcfg = bars, tcfg, bcfg
        self.funding = funding or {}
        self.atr = atr_wilder(bars, tcfg.atr_period)

    def _channel(self, i: int, n: int) -> tuple[float, float] | None:
        """(máximo, mínimo) de las n velas anteriores a i, sin incluir i."""
        if i < n:
            return None
        window = self.bars[i - n:i]
        return max(b.h for b in window), min(b.l for b in window)

    def run(self) -> dict:
        bars, cfg, t = self.bars, self.bcfg, self.tcfg
        step = t.interval_minutes * 60_000
        cash = cfg.initial_equity
        pos: _Pos | None = None
        pending_entry = 0          # dirección a abrir en la apertura de la siguiente vela
        pending_entry_atr = None
        pending_exit = False
        trades: list[Trade] = []
        curve: list[tuple[int, float]] = []
        stats: Counter = Counter()
        skipped: Counter = Counter()
        funding_hours = funding_assumed = 0

        def close(p: _Pos, price: float, reason: str, fee_rate: float, i: int):
            nonlocal cash
            d = p.direction
            gross = d * p.qty * (price - p.entry_price)
            exit_fee = p.qty * price * fee_rate
            cash += gross - exit_fee
            fees = p.fees + exit_fee
            net = gross - fees - p.funding
            trades.append(Trade(
                "largo" if d == 1 else "corto", "turtle_s1", "donchian", "canal",
                utc(bars[p.entry_index].t).isoformat(), utc(bars[i].t).isoformat(),
                p.entry_index, i, "market", round(p.entry_price, 4), round(price, 4),
                round(p.stop, 4), 0.0, p.qty, round(p.qty * p.entry_price, 4),
                round(p.risk_usd, 6), round(gross, 6), round(fees, 6), round(p.funding, 6),
                round(net, 6), round(net / p.risk_usd, 4), reason, i - p.entry_index, 0.0, 0.0))

        for i, bar in enumerate(bars):
            # 1) Funding de las horas en punto dentro de la vela, si ya había posición.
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

            # 2) Órdenes decididas al cierre anterior, en la apertura de esta vela.
            if pending_exit and pos is not None:
                close(pos, bar.o * (1 - pos.direction * cfg.slippage), "channel", cfg.taker_fee, i)
                pos = None
            if pending_entry and pos is None:
                d = pending_entry
                price = bar.o * (1 + d * cfg.slippage)
                stop = price - d * t.stop_atr * pending_entry_atr
                qty, notional, risk_usd, why = size_position(cash, price, stop, cfg)
                if why:
                    skipped[why] += 1
                else:
                    fee = notional * cfg.taker_fee
                    cash -= fee
                    pos = _Pos(d, qty, price, i, stop, risk_usd, fee)
            pending_entry, pending_exit, pending_entry_atr = 0, False, None

            # 3) Stop por toque durante la vela.
            if pos is not None:
                d = pos.direction
                if d * (bar.o - pos.stop) <= 0 and pos.entry_index < i:
                    close(pos, bar.o * (1 - d * cfg.slippage), "stop_gap", cfg.taker_fee, i)
                    pos = None
                elif (bar.l <= pos.stop) if d == 1 else (bar.h >= pos.stop):
                    close(pos, pos.stop * (1 - d * cfg.slippage), "stop", cfg.taker_fee, i)
                    pos = None

            # 4) Señales al cierre de i (solo velas 0..i).
            entry_ch = self._channel(i, t.entry_bars)
            exit_ch = self._channel(i, t.exit_bars)
            if entry_ch is not None and exit_ch is not None and self.atr[i] is not None:
                hi, lo = entry_ch
                xhi, xlo = exit_ch
                if pos is not None:
                    if (pos.direction == 1 and bar.c < xlo) or (pos.direction == -1 and bar.c > xhi):
                        pending_exit = True
                        stats["exit_signals"] += 1
                want = 0
                if bar.c > hi and t.allow_long:
                    want = 1
                elif bar.c < lo and t.allow_short:
                    want = -1
                if want:
                    stats["entry_signals"] += 1
                    flat_next = pos is None or pending_exit or pos.direction != want
                    if pos is not None and pos.direction != want and not pending_exit:
                        pending_exit = True      # señal contraria: cerrar y girar
                        stats["reversals"] += 1
                    if flat_next:
                        pending_entry, pending_entry_atr = want, self.atr[i]

            mtm = pos.direction * pos.qty * (bar.c - pos.entry_price) if pos else 0.0
            curve.append((bar.t, cash + mtm))

        if pos is not None:
            last = len(bars) - 1
            close(pos, bars[last].c * (1 - pos.direction * cfg.slippage), "end_of_data", cfg.taker_fee, last)
            curve[-1] = (bars[last].t, cash)

        return {"trades": trades, "equity": curve, "strategy_stats": dict(stats),
                "skipped": dict(skipped), "funding_hours": funding_hours,
                "funding_hours_assumed": funding_assumed, "final_equity": cash}
