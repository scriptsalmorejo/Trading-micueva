"""Estrategia ruptura -> retesteo -> confirmación sobre niveles, con filtro de sesgo.

Se llama a `on_bar(i)` vela a vela, al cierre de la vela i. Solo usa información
disponible hasta ese cierre. Devuelve los planes confirmados en esa vela.

Niveles:
- Máximo, mínimo y cierre del día UTC anterior (si está completo al 90 %).
- Pivotes confirmados de las últimas `pivot_lookback_bars` velas.
- VWAP diario (reclaim/rechazo), desde la `vwap_min_bars_in_day`-ésima vela del día.

Secuencia (largos; cortos en espejo):
1. Ruptura: el cierre anterior estaba en o por debajo del nivel (+ margen) y el actual
   cierra por encima del nivel + margen.
2. Retesteo: en las siguientes `max_retest_bars` velas, el mínimo vuelve a tocar el
   nivel (± margen) sin que ningún cierre lo pierda.
3. Confirmación: un cierre supera el máximo de la vela de retesteo + margen.
Entrada: zona entre ese gatillo y gatillo + `entry_chase_atr`·ATR.
Stop: mínimo entre retesteo y confirmación - margen. Se invalida al tocarlo.
Objetivo: el primer nivel en contra o la proyección 2R, lo que esté antes.
"""

from collections import Counter
from dataclasses import dataclass

from config import StrategyConfig
from data import Bar
from indicators import (DAY_MS, atr_wilder, confirmed_pivots, daily_vwap, ema,
                        higher_tf_trend, relative_volatility, same_slot_volume_baseline)


@dataclass
class Level:
    id: str
    kind: str              # prior_high | prior_low | prior_close | pivot_high | pivot_low | vwap
    price: float | None    # None = VWAP dinámico
    available_from: int    # índice de la vela a cuyo cierre ya se conoce
    origin: int = -1       # vela del pivote (para podar)


@dataclass
class Setup:
    level: Level
    direction: int         # +1 largo, -1 corto
    breakout: int
    retest: int | None = None


@dataclass
class Bias:
    long: float
    short: float
    net: float
    coverage: float
    components: dict


@dataclass
class Plan:
    direction: int
    setup: str
    level_id: str
    level_kind: str
    level_price: float
    breakout_index: int
    retest_index: int
    confirm_index: int
    trigger: float
    worst_entry: float
    stop: float
    target: float
    target_source: str
    reward_risk: float
    risk_per_unit: float
    bias: Bias


def _sign(x: float) -> int:
    return (x > 0) - (x < 0)


def _clip(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


class Strategy:
    def __init__(self, bars: list[Bar], cfg: StrategyConfig | None = None):
        self.bars = bars
        self.cfg = cfg = cfg or StrategyConfig()
        closes = [b.c for b in bars]
        self.ema_fast = ema(closes, cfg.ema_fast)
        self.ema_slow = ema(closes, cfg.ema_slow)
        self.ema_trend = ema(closes, cfg.ema_trend)
        self.atr = atr_wilder(bars, cfg.atr_period)
        self.vwap, self.vwap_n = daily_vwap(bars)
        self.vol_base = same_slot_volume_baseline(bars, cfg.volume_baseline_days, cfg.interval_minutes)
        self.pivots = confirmed_pivots(bars, cfg.pivot_span) if cfg.use_pivots else {}
        self.htf_trend = (higher_tf_trend(bars, cfg.regime_trend_tf_minutes, cfg.regime_trend_ema,
                                          cfg.interval_minutes) if cfg.use_regime_trend else None)
        self.rel_vol = (relative_volatility(bars, self.atr, cfg.regime_vol_window_bars)
                        if cfg.use_regime_vol else None)
        self.step = cfg.interval_minutes * 60_000
        self.bars_per_day = DAY_MS // self.step
        self.levels: dict[str, Level] = {}
        self.active: dict[tuple[str, int], Setup] = {}
        self.cooldown: dict[tuple[str, int], int] = {}
        self.day: int | None = None
        self.day_agg: dict | None = None
        self.stats: Counter = Counter()
        if cfg.mode not in ("breakout", "fade"):
            raise ValueError(f"modo desconocido: {cfg.mode}")
        # En modo fade la ruptura alcista fallida da cortos: se vigilan las dos direcciones
        # de ruptura y se filtra por la dirección de la operación.
        self.dirs = [d for d, ok in ((1, cfg.allow_long), (-1, cfg.allow_short)) if ok]
        if cfg.mode == "fade":
            self.dirs = [-d for d in self.dirs]
        if cfg.use_vwap_level:
            self.levels["vwap"] = Level("vwap", "vwap", None, 0)

    # ------------------------------------------------------------ utilidades

    def buffer(self, i: int) -> float | None:
        atr = self.atr[i]
        if atr is None:
            return None
        return max(self.bars[i].c * 1e-5, atr * self.cfg.level_buffer_atr)

    def level_price(self, level: Level, i: int) -> float | None:
        if level.price is not None:
            return level.price
        if self.vwap_n[i] < self.cfg.vwap_min_bars_in_day:
            return None
        return self.vwap[i]

    def bias(self, i: int) -> Bias:
        cfg, b = self.cfg, self.bars[i]
        sig: dict[str, float] = {}
        if self.vwap[i] is not None and self.vwap_n[i] >= cfg.vwap_min_bars_in_day:
            sig["vwap"] = _sign(b.c - self.vwap[i])
        if self.ema_fast[i] is not None and self.ema_slow[i] is not None:
            sig["ema"] = _sign(self.ema_fast[i] - self.ema_slow[i])
        if self.ema_trend[i] is not None:
            sig["trend"] = _sign(b.c - self.ema_trend[i])
        if self.atr[i] and self.vol_base[i]:
            sig["participation"] = (_clip((b.c - b.o) / self.atr[i]) *
                                    _clip(b.v / self.vol_base[i] - 1, 0, 1))
        k = cfg.flow_lookback_bars
        window = self.bars[i - k + 1:i + 1] if i + 1 >= k else []
        if window and all(x.tb is not None for x in window):
            vol = sum(x.v for x in window)
            if vol > 0:
                imbalance = (2 * sum(x.tb for x in window) - vol) / vol
                sig["flow"] = _clip(imbalance / cfg.flow_full_scale)
        w = cfg.weights
        long = sum(w[n] * max(s, 0) for n, s in sig.items())
        short = sum(w[n] * max(-s, 0) for n, s in sig.items())
        return Bias(round(long, 2), round(short, 2), round(long - short, 2),
                    sum(w[n] for n in sig), {n: round(s, 3) for n, s in sig.items()})

    # ------------------------------------------------------------ niveles

    def _refresh_levels(self, i: int) -> None:
        b = self.bars[i]
        day = b.t // DAY_MS
        if day != self.day:
            for key in [k for k, lv in self.levels.items() if lv.kind.startswith("prior_")]:
                del self.levels[key]
            prev = self.day_agg
            if (self.cfg.use_prior_day_levels and prev is not None and self.day is not None
                    and day == self.day + 1 and prev["n"] >= 0.9 * self.bars_per_day):
                for kind in ("high", "low", "close"):
                    lid = f"prior_{kind}_{self.day}"
                    # El día anterior queda completo al cierre de su última vela (i - 1).
                    self.levels[lid] = Level(lid, f"prior_{kind}", prev[kind[0]], i - 1)
            self.day = day
            self.day_agg = {"h": b.h, "l": b.l, "c": b.c, "n": 1}
        else:
            agg = self.day_agg
            agg["h"], agg["l"], agg["c"], agg["n"] = max(agg["h"], b.h), min(agg["l"], b.l), b.c, agg["n"] + 1
        for k, kind, price in self.pivots.get(i, []):
            lid = f"{kind}_{k}"
            self.levels[lid] = Level(lid, kind, price, i, k)
        limit = i - self.cfg.pivot_lookback_bars
        for key in [k for k, lv in self.levels.items() if lv.kind.startswith("pivot") and lv.origin < limit]:
            del self.levels[key]

    # ------------------------------------------------------------ secuencia

    def _advance(self, s: Setup, j: int) -> str:
        bars, d = self.bars, s.direction
        level = self.level_price(s.level, j)
        buf = self.buffer(j)
        if level is None:
            return "level_reset"
        if d * (bars[j].c - level) < -buf:
            return "failed_breakout"
        if s.retest is not None:
            r = s.retest
            trigger = bars[r].h + self.buffer(r) if d == 1 else bars[r].l - self.buffer(r)
            if d * (bars[j].c - trigger) >= 0:
                return "confirmed"
        extreme = bars[j].l if d == 1 else bars[j].h
        if s.retest is None and d * (extreme - level) <= buf:
            s.retest = j
        if s.retest is None and j - s.breakout >= self.cfg.max_retest_bars:
            return "retest_expired"
        if s.retest is not None and j - s.retest >= self.cfg.max_retest_bars:
            return "confirmation_expired"
        return "active"

    def _plan(self, s: Setup, i: int) -> Plan | None:
        """Plan de continuación tras ruptura -> retesteo -> confirmación."""
        cfg, bars, d, r = self.cfg, self.bars, s.direction, s.retest
        atr = self.atr[i]
        buf_r = self.buffer(r)
        trigger = bars[r].h + buf_r if d == 1 else bars[r].l - buf_r
        worst = trigger + d * max(bars[i].c * 1e-5, atr * cfg.entry_chase_atr)
        pullback = bars[r:i]
        stop = (min(b.l for b in pullback) - buf_r) if d == 1 else (max(b.h for b in pullback) + buf_r)
        setup = "vwap_reclaim" if s.level.price is None else "breakout_retest"
        return self._finish_plan(s, i, d, setup, r, trigger, worst, stop)

    def _fade_plan(self, s: Setup, i: int) -> Plan | None:
        """Plan contrario cuando la ruptura falla: la vela i cierra al otro lado del nivel.
        Entrada desde el cierre de i hasta 0,25·ATR más allá; stop tras el extremo de la
        ruptura fallida (velas breakout..i) más el margen."""
        cfg, bars = self.cfg, self.bars
        d = -s.direction
        atr, buf = self.atr[i], self.buffer(i)
        trigger = bars[i].c
        worst = trigger + d * max(bars[i].c * 1e-5, atr * cfg.entry_chase_atr)
        excursion = bars[s.breakout:i + 1]
        stop = (min(b.l for b in excursion) - buf) if d == 1 else (max(b.h for b in excursion) + buf)
        r = s.retest if s.retest is not None else s.breakout
        return self._finish_plan(s, i, d, "failed_breakout_fade", r, trigger, worst, stop)

    def _finish_plan(self, s: Setup, i: int, d: int, setup: str, r: int, trigger: float,
                     worst: float, stop: float) -> Plan | None:
        cfg, bars = self.cfg, self.bars
        atr = self.atr[i]
        risk = d * (worst - stop)
        if risk <= 0:
            self.stats["skip_invalid_risk"] += 1
            return None
        if risk < cfg.min_risk_atr * atr:
            self.stats["skip_stop_too_tight"] += 1
            return None
        if risk > cfg.max_risk_atr * atr:
            self.stats["skip_stop_too_wide"] += 1
            return None

        candidates = []
        for lv in self.levels.values():
            if lv.available_from > i:
                continue
            p = self.level_price(lv, i)
            if p is not None and d * (p - worst) > 0:
                candidates.append((p, lv.kind))
        candidates += [(worst + d * k * risk, f"{k}R") for k in (2, 3)]
        candidates = sorted((c for c in candidates if c[0] > 0), key=lambda c: d * (c[0] - worst))
        target, source = candidates[0]
        rr = d * (target - worst) / risk
        if rr < cfg.min_reward_risk:
            self.stats["skip_reward_risk"] += 1
            return None

        b = bars[i]
        if d * ((b.l if d == 1 else b.h) - stop) <= 0:
            self.stats["skip_invalidated_on_confirmation"] += 1
            return None
        if d * ((b.h if d == 1 else b.l) - target) >= 0:
            self.stats["skip_target_already_touched"] += 1
            return None
        if d * (b.c - worst) > 0:
            self.stats["skip_missed_entry"] += 1
            return None

        bias = self.bias(i)
        if cfg.use_bias_filter and d * bias.net < cfg.min_bias_net:
            self.stats["skip_bias"] += 1
            return None

        if self.htf_trend is not None and self.htf_trend[i] != d:
            self.stats["skip_regime_trend"] += 1
            return None
        if self.rel_vol is not None and (self.rel_vol[i] is None
                                         or self.rel_vol[i] < cfg.regime_vol_min_ratio):
            self.stats["skip_regime_vol"] += 1
            return None

        self.stats["plans"] += 1
        return Plan(d, setup, s.level.id, s.level.kind, self.level_price(s.level, i), s.breakout, r, i,
                    trigger, worst, stop, target, source, rr, risk, bias)

    # ------------------------------------------------------------ API

    def on_bar(self, i: int) -> list[Plan]:
        bars = self.bars
        if i > 0 and bars[i].t - bars[i - 1].t != self.step:
            self.active.clear()          # hueco en los datos: se descartan setups abiertos
            self.stats["gap_resets"] += 1
        self._refresh_levels(i)
        if i == 0 or self.atr[i] is None or self.atr[i - 1] is None:
            return []

        plans = []
        for key, s in list(self.active.items()):
            result = self._advance(s, i)
            if result == "active":
                continue
            del self.active[key]
            self.cooldown[key] = i
            self.stats[result] += 1
            plan = None
            if self.cfg.mode == "fade":
                if result == "failed_breakout":
                    plan = self._fade_plan(s, i)
            elif result == "confirmed":
                plan = self._plan(s, i)
            if plan is not None:
                plans.append(plan)

        buf_now, buf_prev = self.buffer(i), self.buffer(i - 1)
        brk_now = buf_now
        if self.cfg.breakout_buffer_atr is not None:
            brk_now = max(bars[i].c * 1e-5, self.atr[i] * self.cfg.breakout_buffer_atr)
        vol_ok = True
        if self.cfg.breakout_min_rel_volume > 0:
            base = self.vol_base[i]
            vol_ok = base is not None and bars[i].v >= self.cfg.breakout_min_rel_volume * base
        for level in list(self.levels.values()):
            if level.available_from > i - 1 or level.kind in self.cfg.exclude_setup_levels:
                continue
            cur, prev = self.level_price(level, i), self.level_price(level, i - 1)
            if cur is None or prev is None:
                continue
            for d in self.dirs:
                key = (level.id, d)
                if key in self.active or self.cooldown.get(key, -1) >= i:
                    continue
                if d * (bars[i - 1].c - prev) <= buf_prev and d * (bars[i].c - cur) > brk_now:
                    if not vol_ok:
                        self.stats["skip_breakout_volume"] += 1
                        continue
                    self.active[key] = Setup(level, d, i)
                    self.stats["breakouts"] += 1
        return plans
