"""Indicadores causales: el valor en el índice i solo usa velas 0..i.

Devuelven listas alineadas con las velas; None mientras no hay datos suficientes.
"""

import bisect
from collections import deque

from data import Bar

DAY_MS = 86_400_000


def ema(values: list[float], period: int) -> list[float | None]:
    """EMA inicializada con la media simple de las primeras `period` observaciones."""
    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out
    alpha = 2 / (period + 1)
    current = sum(values[:period]) / period
    out[period - 1] = current
    for i in range(period, len(values)):
        current = alpha * values[i] + (1 - alpha) * current
        out[i] = current
    return out


def atr_wilder(bars: list[Bar], period: int) -> list[float | None]:
    """ATR de Wilder: necesita `period` true ranges (period + 1 velas)."""
    out: list[float | None] = [None] * len(bars)
    trs = []
    current = None
    for i in range(1, len(bars)):
        b, prev = bars[i], bars[i - 1].c
        tr = max(b.h - b.l, abs(b.h - prev), abs(b.l - prev))
        if current is None:
            trs.append(tr)
            if len(trs) == period:
                current = sum(trs) / period
                out[i] = current
        else:
            current = (current * (period - 1) + tr) / period
            out[i] = current
    return out


def daily_vwap(bars: list[Bar]) -> tuple[list[float | None], list[int]]:
    """VWAP aproximado por OHLCV, reiniciado a las 00:00 UTC.
    Devuelve también cuántas velas del día van (1 en la primera)."""
    out: list[float | None] = [None] * len(bars)
    count = [0] * len(bars)
    day, pv, vol, n = None, 0.0, 0.0, 0
    for i, b in enumerate(bars):
        d = b.t // DAY_MS
        if d != day:
            day, pv, vol, n = d, 0.0, 0.0, 0
        tp = (b.h + b.l + b.c) / 3
        pv += tp * b.v
        vol += b.v
        n += 1
        out[i] = pv / vol if vol > 0 else None
        count[i] = n
    return out, count


def same_slot_volume_baseline(bars: list[Bar], days: int, interval_minutes: int) -> list[float | None]:
    """Media del volumen de la misma franja horaria en los `days` días anteriores."""
    step = interval_minutes * 60_000
    per_day = DAY_MS // step
    history: dict[int, deque] = {}
    out: list[float | None] = [None] * len(bars)
    for i, b in enumerate(bars):
        slot = (b.t // step) % per_day
        q = history.setdefault(slot, deque(maxlen=days))
        if len(q) == days:
            mean = sum(q) / days
            out[i] = mean if mean > 0 else None
        q.append(b.v)
    return out


def confirmed_pivots(bars: list[Bar], span: int) -> dict[int, list[tuple[int, str, float]]]:
    """Pivotes estrictos con `span` velas a cada lado.
    Se indexan por la vela en la que quedan confirmados (pivote + span)."""
    out: dict[int, list[tuple[int, str, float]]] = {}
    for k in range(span, len(bars) - span):
        neighbors = bars[k - span:k] + bars[k + 1:k + span + 1]
        if all(bars[k].h > n.h for n in neighbors):
            out.setdefault(k + span, []).append((k, "pivot_high", bars[k].h))
        if all(bars[k].l < n.l for n in neighbors):
            out.setdefault(k + span, []).append((k, "pivot_low", bars[k].l))
    return out


def higher_tf_trend(bars: list[Bar], tf_minutes: int, period: int,
                    interval_minutes: int) -> list[int | None]:
    """Signo (+1/-1/0) de cierre frente a EMA(period) en un marco superior (p. ej. 4 h).
    Solo usa velas del marco superior ya cerradas: una vela de 4 h se cierra con la
    última vela de 15m de su bloque UTC. Antes de eso se mantiene el valor anterior."""
    tf_ms, step = tf_minutes * 60_000, interval_minutes * 60_000
    alpha = 2 / (period + 1)
    seed: list[float] = []
    current: float | None = None
    last_close: float | None = None
    out: list[int | None] = [None] * len(bars)
    value: int | None = None
    for i, b in enumerate(bars):
        if (b.t + step) % tf_ms == 0:            # cierra un bloque del marco superior
            last_close = b.c
            if current is None:
                seed.append(b.c)
                if len(seed) == period:
                    current = sum(seed) / period
            else:
                current = alpha * b.c + (1 - alpha) * current
            if current is not None:
                value = (last_close > current) - (last_close < current)
        out[i] = value
    return out


def relative_volatility(bars: list[Bar], atr: list[float | None],
                        window: int) -> list[float | None]:
    """ATR/precio dividido por su mediana en las últimas `window` velas (incluida i)."""
    out: list[float | None] = [None] * len(bars)
    fifo: deque = deque()
    ordered: list[float] = []
    for i, b in enumerate(bars):
        if atr[i] is None or b.c <= 0:
            continue
        x = atr[i] / b.c
        fifo.append(x)
        bisect.insort(ordered, x)
        if len(fifo) > window:
            old = fifo.popleft()
            del ordered[bisect.bisect_left(ordered, old)]
        if len(fifo) == window:
            mid = window // 2
            med = ordered[mid] if window % 2 else (ordered[mid - 1] + ordered[mid]) / 2
            out[i] = x / med if med > 0 else None
    return out


def rsi_wilder(values: list[float], period: int) -> list[float | None]:
    """RSI de Wilder: medias iniciales simples de `period` cambios y luego suavizado."""
    out: list[float | None] = [None] * len(values)
    if len(values) <= period:
        return out
    gains = losses = 0.0
    for k in range(1, period + 1):
        diff = values[k] - values[k - 1]
        gains += max(diff, 0.0)
        losses += max(-diff, 0.0)
    avg_g, avg_l = gains / period, losses / period

    def value() -> float:
        return 100.0 if avg_l == 0 else 100 - 100 / (1 + avg_g / avg_l)

    out[period] = value()
    for k in range(period + 1, len(values)):
        diff = values[k] - values[k - 1]
        avg_g = (avg_g * (period - 1) + max(diff, 0.0)) / period
        avg_l = (avg_l * (period - 1) + max(-diff, 0.0)) / period
        out[k] = value()
    return out


def adx_wilder(bars: list[Bar], period: int) -> list[float | None]:
    """ADX de Wilder: TR y DM suavizados (suma de Wilder), DX y ADX como media de Wilder.
    El primer valor sale en la vela 2·period − 1 (necesita period DX)."""
    out: list[float | None] = [None] * len(bars)
    tr_s = p_s = m_s = 0.0
    dx: list[float] = []
    adx = None
    for i in range(1, len(bars)):
        b, prev = bars[i], bars[i - 1]
        up, down = b.h - prev.h, prev.l - b.l
        pdm = up if up > down and up > 0 else 0.0
        mdm = down if down > up and down > 0 else 0.0
        tr = max(b.h - b.l, abs(b.h - prev.c), abs(b.l - prev.c))
        if i <= period:
            tr_s, p_s, m_s = tr_s + tr, p_s + pdm, m_s + mdm
            if i < period:
                continue
        else:
            tr_s = tr_s - tr_s / period + tr
            p_s = p_s - p_s / period + pdm
            m_s = m_s - m_s / period + mdm
        pdi = 100 * p_s / tr_s if tr_s > 0 else 0.0
        mdi = 100 * m_s / tr_s if tr_s > 0 else 0.0
        d = 100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi > 0 else 0.0
        if adx is None:
            dx.append(d)
            if len(dx) == period:
                adx = sum(dx) / period
                out[i] = adx
        else:
            adx = (adx * (period - 1) + d) / period
            out[i] = adx
    return out


def higher_tf_ema(bars: list[Bar], tf_minutes: int, period: int,
                  interval_minutes: int) -> list[float | None]:
    """EMA (semilla SMA) de los cierres de un marco superior, solo con bloques ya cerrados.
    Mismo criterio que higher_tf_trend: el bloque cierra con su última vela del marco inferior."""
    tf_ms, step = tf_minutes * 60_000, interval_minutes * 60_000
    alpha = 2 / (period + 1)
    seed: list[float] = []
    current: float | None = None
    out: list[float | None] = [None] * len(bars)
    for i, b in enumerate(bars):
        if (b.t + step) % tf_ms == 0:
            if current is None:
                seed.append(b.c)
                if len(seed) == period:
                    current = sum(seed) / period
            else:
                current = alpha * b.c + (1 - alpha) * current
        out[i] = current
    return out
