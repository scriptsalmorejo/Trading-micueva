"""Descarga, carga y validación de velas y funding.

Fuentes:
- Hyperliquid: API pública /info (candleSnapshot y fundingHistory). Solo guarda
  las 5000 velas más recientes por intervalo: en 15m son ~52 días.
- Binance (data.binance.vision): ficheros históricos de BTCUSDT perpetuo. Permite
  años de historia e incluye el volumen comprador agresor (taker buy).
- CSV propio con columnas: open_time_ms,open,high,low,close,volume[,taker_buy_volume]

Solo usa la biblioteca estándar.
"""

import csv
import io
import json
import math
import random
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

HL_INFO_URL = "https://api.hyperliquid.xyz/info"
BINANCE_VISION = "https://data.binance.vision/data/futures/um"
HOUR_MS = 3_600_000


def interval_label(minutes: int) -> str:
    """15 -> '15m', 60 -> '1h', 240 -> '4h', 1440 -> '1d' (formato de Binance y Hyperliquid)."""
    if minutes % 1440 == 0:
        return f"{minutes // 1440}d"
    return f"{minutes // 60}h" if minutes % 60 == 0 else f"{minutes}m"


@dataclass(slots=True)
class Bar:
    t: int            # apertura de la vela, ms UTC
    o: float
    h: float
    l: float
    c: float
    v: float
    tb: float | None = None  # volumen comprador agresor, si la fuente lo da


def utc(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def now_ms() -> int:
    return int(time.time() * 1000)


# ---------------------------------------------------------------- HTTP

def _post_json(url: str, payload: dict, retries: int = 4) -> object:
    body = json.dumps(payload).encode()
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read())
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt == retries - 1:
                raise RuntimeError(f"Fallo al consultar {url}: {error}") from error
            time.sleep(1.5 * (attempt + 1))
    return None


def _get_bytes(url: str) -> bytes | None:
    """Devuelve None si el fichero no existe (404)."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "breakout15m/1.0"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


# ---------------------------------------------------------------- Hyperliquid

def download_hl_candles(coin: str = "BTC", interval_minutes: int = 15) -> list[Bar]:
    """Las ~5000 velas más recientes. Descarta la vela en curso (sin cerrar)."""
    step = interval_minutes * 60_000
    end = now_ms()
    start = end - 5000 * step
    rows: dict[int, Bar] = {}
    cursor = start
    while cursor < end:
        data = _post_json(HL_INFO_URL, {"type": "candleSnapshot", "req": {
            "coin": coin, "interval": interval_label(interval_minutes), "startTime": cursor, "endTime": end}})
        if not data:
            break
        for r in data:
            t = int(r["t"])
            rows[t] = Bar(t, float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"]), float(r["v"]))
        last = max(int(r["t"]) for r in data)
        if last + step <= cursor:
            break
        cursor = last + step
        time.sleep(0.25)
    closed_before = now_ms()
    return [rows[t] for t in sorted(rows) if t + step <= closed_before]


def download_hl_funding(coin: str, start_ms: int, end_ms: int) -> dict[int, float]:
    """Funding horario real de Hyperliquid: {hora_ms: tasa}. Tasa positiva = pagan los largos."""
    out: dict[int, float] = {}
    cursor = start_ms
    while cursor < end_ms:
        data = _post_json(HL_INFO_URL, {"type": "fundingHistory", "coin": coin,
                                        "startTime": cursor, "endTime": end_ms})
        if not data:
            break
        for r in data:
            out[int(r["time"]) // HOUR_MS * HOUR_MS] = float(r["fundingRate"])
        last = max(int(r["time"]) for r in data)
        if last < cursor:
            break
        cursor = last + 1
        time.sleep(0.25)
    return out


# ---------------------------------------------------------------- Binance

def _parse_binance_csv(raw: bytes) -> list[Bar]:
    bars = []
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for name in zf.namelist():
            text = zf.read(name).decode()
            for row in csv.reader(io.StringIO(text)):
                if not row or not row[0].strip().isdigit():
                    continue  # cabecera
                t = int(row[0])
                if t > 10**14:      # microsegundos -> ms
                    t //= 1000
                bars.append(Bar(t, float(row[1]), float(row[2]), float(row[3]), float(row[4]),
                                float(row[5]), float(row[9])))
    return bars


def _months(start: str, end: str):
    y, m = map(int, start.split("-"))
    ey, em = map(int, end.split("-"))
    while (y, m) <= (ey, em):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def download_binance_klines(symbol: str = "BTCUSDT", interval_minutes: int = 15,
                            start_month: str = "2024-01", end_month: str | None = None,
                            verbose: bool = True) -> list[Bar]:
    """Meses completos en zip mensual; el mes en curso, día a día hasta ayer."""
    iv = interval_label(interval_minutes)
    today = datetime.now(timezone.utc).date()
    end_month = end_month or f"{today.year}-{today.month:02d}"
    bars: list[Bar] = []
    for y, m in _months(start_month, end_month):
        url = f"{BINANCE_VISION}/monthly/klines/{symbol}/{iv}/{symbol}-{iv}-{y}-{m:02d}.zip"
        raw = _get_bytes(url)
        if raw is not None:
            bars += _parse_binance_csv(raw)
            if verbose:
                print(f"  {y}-{m:02d}: mensual OK")
            continue
        day = date(y, m, 1)
        got = 0
        while day.month == m and day < today:
            url = f"{BINANCE_VISION}/daily/klines/{symbol}/{iv}/{symbol}-{iv}-{day.isoformat()}.zip"
            raw = _get_bytes(url)
            if raw is not None:
                bars += _parse_binance_csv(raw)
                got += 1
            day += timedelta(days=1)
        if verbose:
            print(f"  {y}-{m:02d}: {got} ficheros diarios")
    return bars


def download_binance_funding(symbol: str = "BTCUSDT", start_month: str = "2020-01",
                             end_month: str | None = None) -> dict[int, float]:
    """Funding real de Binance (cada 8 h) repartido en tasas horarias: {hora_ms: tasa}.
    La tasa liquidada en T cubre (T - n h, T]; se asigna tasa/n a cada una de esas n horas,
    con la misma convención que Hyperliquid (positiva = pagan los largos)."""
    today = datetime.now(timezone.utc).date()
    end_month = end_month or f"{today.year}-{today.month:02d}"
    out: dict[int, float] = {}
    for y, m in _months(start_month, end_month):
        url = f"{BINANCE_VISION}/monthly/fundingRate/{symbol}/{symbol}-fundingRate-{y}-{m:02d}.zip"
        raw = _get_bytes(url)
        if raw is None:
            continue
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            for name in zf.namelist():
                for row in csv.reader(io.StringIO(zf.read(name).decode())):
                    if not row or not row[0].strip().isdigit():
                        continue
                    t = int(row[0]) // HOUR_MS * HOUR_MS
                    n = int(row[1]) if row[1].strip() else 8
                    rate = float(row[2])
                    for k in range(n):
                        out[t - k * HOUR_MS] = rate / n
    return out


# ---------------------------------------------------------------- CSV y validación

def save_csv(bars: list[Bar], path: str) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["open_time_ms", "open", "high", "low", "close", "volume", "taker_buy_volume"])
        for b in bars:
            w.writerow([b.t, b.o, b.h, b.l, b.c, b.v, "" if b.tb is None else b.tb])


def load_csv(path: str) -> list[Bar]:
    bars = []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            tb = row.get("taker_buy_volume")
            bars.append(Bar(int(row["open_time_ms"]), float(row["open"]), float(row["high"]),
                            float(row["low"]), float(row["close"]), float(row["volume"]),
                            float(tb) if tb not in (None, "") else None))
    return bars


def save_funding(funding: dict[int, float], path: str) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["hour_ms", "rate"])
        for t in sorted(funding):
            w.writerow([t, funding[t]])


def load_funding(path: str) -> dict[int, float]:
    with open(path, newline="") as f:
        return {int(r["hour_ms"]): float(r["rate"]) for r in csv.DictReader(f)}


def clean_bars(bars: list[Bar], interval_minutes: int = 15) -> tuple[list[Bar], dict]:
    """Ordena, quita duplicados y velas imposibles o fuera de la rejilla. Cuenta huecos."""
    step = interval_minutes * 60_000
    seen: dict[int, Bar] = {}
    dropped = 0
    for b in bars:
        ok = (b.t % step == 0 and all(math.isfinite(x) and x > 0 for x in (b.o, b.h, b.l, b.c))
              and b.v >= 0 and b.l <= min(b.o, b.c) and b.h >= max(b.o, b.c))
        if ok:
            seen[b.t] = b
        else:
            dropped += 1
    out = [seen[t] for t in sorted(seen)]
    gaps = sum(1 for a, b in zip(out, out[1:]) if b.t - a.t != step)
    missing = sum((b.t - a.t) // step - 1 for a, b in zip(out, out[1:]) if b.t - a.t != step)
    report = {"bars": len(out), "dropped_invalid": dropped, "gaps": gaps, "missing_bars": missing,
              "from": utc(out[0].t).isoformat() if out else None,
              "to": utc(out[-1].t).isoformat() if out else None,
              "has_taker_buy": bool(out) and all(b.tb is not None for b in out)}
    return out, report


# ---------------------------------------------------------------- Sintéticos (pruebas)

def synthetic_bars(days: int = 60, seed: int = 7, start_price: float = 90_000.0,
                   interval_minutes: int = 15, with_taker: bool = True,
                   drift_scale: float = 1.0) -> list[Bar]:
    """Paseo aleatorio con volatilidad cambiante y patrón horario de volumen.
    Solo sirve para comprobar que el código funciona; no dice nada de la estrategia."""
    rng = random.Random(seed)
    step = interval_minutes * 60_000
    n = days * 24 * 60 // interval_minutes
    t0 = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    price, vol, drift = start_price, 0.002, 0.0
    bars = []
    for i in range(n):
        if i % 96 == 0:
            drift = rng.gauss(0, 0.0003) * drift_scale
        vol = min(0.006, max(0.0008, vol * math.exp(rng.gauss(0, 0.05))))
        hour = ((t0 + i * step) // HOUR_MS) % 24
        seasonal = 1.6 if 13 <= hour <= 16 else 0.7 if hour < 6 else 1.0
        o = price
        ret = drift + rng.gauss(0, vol * math.sqrt(seasonal))
        c = o * math.exp(ret)
        h = max(o, c) * math.exp(abs(rng.gauss(0, vol * 0.6)))
        l = min(o, c) * math.exp(-abs(rng.gauss(0, vol * 0.6)))
        v = rng.lognormvariate(math.log(150 * seasonal), 0.4) * (1 + 40 * abs(ret))
        tb = None
        if with_taker:
            share = min(0.95, max(0.05, 0.5 + ret / (vol * 8) + rng.gauss(0, 0.05)))
            tb = v * share
        bars.append(Bar(t0 + i * step, o, h, l, c, v, tb))
        price = c
    return bars
