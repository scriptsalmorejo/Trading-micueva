"""Bot de tendencia (Turtle System 1 diario) para la TESTNET de Hyperliquid. Fase 2.

SOLO TESTNET. La URL de mainnet no se usa para operar en ningún caso.

Qué hace cada día, poco después de las 00:00 UTC (`python bot.py ejecutar`):
1. Comprueba la parada de emergencia, los límites duros y el estado de la cuenta.
2. Lee las velas diarias de BTC de MAINNET (solo lectura: es el mercado que importa y el
   mismo de la fase real) y decide con `trend.turtle_decision`, la misma función del backtest.
3. Concilia con la testnet: posición, stop puesto, operaciones de otros activos.
4. Ejecuta en la testnet: cierre a mercado (IOC reduce-only) y/o entrada a mercado (IOC)
   seguida de un stop-market reduce-only a 2·ATR del precio de ejecución.
5. Guarda el estado y anota cada orden en el diario para compararla con el backtest.

Comandos:
    python bot.py simular      # sin claves: qué haría hoy (no envía nada)
    python bot.py estado       # estado de la cuenta de testnet
    python bot.py ejecutar     # ciclo diario (idempotente: una sola decisión por vela)
    python bot.py parar        # PARADA DE EMERGENCIA: cancela órdenes, cierra y bloquea
    python bot.py reanudar     # quita el bloqueo (solo tras revisar a mano)
    python bot.py comparar     # operaciones del diario frente al backtest del mismo periodo

Claves en .env (nunca en el código, logs ni commits):
    HL_AGENT_PRIVATE_KEY=0x...   # clave de la API wallet (agente), NO la de la wallet principal
    HL_ACCOUNT_ADDRESS=0x...     # dirección pública de la wallet principal
"""

import argparse
import csv
import json
import logging
import math
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from config import BacktestConfig
from data import Bar
from indicators import atr_wilder
from trend import TrendConfig, turtle_decision

TESTNET_URL = "https://api.hyperliquid-testnet.xyz"
MAINNET_URL = "https://api.hyperliquid.xyz"   # solo lectura de velas
DAY_MS = 86_400_000
HERE = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(HERE, "estado")
STATE_FILE = os.path.join(STATE_DIR, "bot_estado.json")
JOURNAL_FILE = os.path.join(STATE_DIR, "diario_testnet.csv")
LOG_FILE = os.path.join(STATE_DIR, "bot.log")
STOP_FILE = os.path.join(STATE_DIR, "PARADA")

log = logging.getLogger("bot")


# ---------------------------------------------------------------- configuración y límites

@dataclass(frozen=True)
class Limits:
    """Límites duros. No se leen de ningún fichero: cambiarlos exige cambiar el código."""
    start_capital_usd: float = 100.0    # capital virtual del bot (la testnet da 1.000 USDC de prueba)
    risk_pct: float = 2.0               # % del capital arriesgado por operación (decisión de Rubén)
    max_daily_loss_pct: float = 6.0     # pérdida desde la ejecución del día anterior que bloquea el bot
    max_drawdown_pct: float = 30.0      # caída desde el máximo de capital que bloquea el bot
    max_entries_per_day: int = 1        # entradas nuevas por día
    max_orders_per_day: int = 6         # órdenes enviadas por día (entradas, cierres y stops)
    max_leverage: float = 1.5           # nocional / capital (el backtest al 2 % no pasó de ~1x)
    max_notional_usd: float = 400.0     # tope absoluto de nocional
    min_notional_usd: float = 10.0      # orden mínima de Hyperliquid
    market_slippage: float = 0.01       # precio límite de las IOC a mercado (1 %)
    stop_slippage: float = 0.05         # precio límite del stop-market una vez disparado
    coin: str = "BTC"


LIMITS = Limits()
TREND = TrendConfig()


class Halt(Exception):
    """Situación que exige revisión manual: el bot se bloquea (fichero PARADA)."""


@dataclass
class State:
    position: int = 0                   # 0, +1, -1 según el bot
    size: float = 0.0
    entry_px: float = 0.0
    stop_px: float = 0.0
    stop_oid: int | None = None
    entry_time: str = ""
    last_candle_t: int = 0              # última vela diaria ya decidida
    day: str = ""                       # día UTC de los contadores
    day_start_equity: float = 0.0
    peak_equity: float = 0.0
    equity_offset: float | None = None  # capital de la cuenta - capital del bot, fijado al empezar
    entries_today: int = 0
    orders_today: int = 0
    history: list = field(default_factory=list)


def load_state() -> State:
    if not os.path.exists(STATE_FILE):
        return State()
    with open(STATE_FILE) as f:
        return State(**json.load(f))


def save_state(st: State) -> None:
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(asdict(st), f, indent=2)
    os.replace(tmp, STATE_FILE)


def journal(row: dict) -> None:
    os.makedirs(STATE_DIR, exist_ok=True)
    fields = ["time_utc", "event", "direction", "size", "price", "ref_price", "slippage_pct",
              "stop", "atr", "equity", "candle", "detail"]
    new = not os.path.exists(JOURNAL_FILE)
    with open(JOURNAL_FILE, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in fields})


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def load_env(path: str = os.path.join(HERE, ".env")) -> dict:
    env = {}
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("HL_AGENT_PRIVATE_KEY", "HL_ACCOUNT_ADDRESS"):
        env.setdefault(k, os.environ.get(k, ""))
    return env


# ---------------------------------------------------------------- redondeos de Hyperliquid

def round_size(sz: float, sz_decimals: int) -> float:
    """Hacia abajo, a los decimales permitidos del activo."""
    q = 10 ** sz_decimals
    return math.floor(sz * q + 1e-9) / q


def round_price(px: float, sz_decimals: int) -> float:
    """5 cifras significativas y como mucho 6 - szDecimals decimales (perpetuos)."""
    return round(float(f"{px:.5g}"), 6 - sz_decimals)


# ---------------------------------------------------------------- acceso al exchange

class Broker:
    """Envoltorio mínimo del SDK, para poder probar el bot sin red."""

    def __init__(self, env: dict):
        from eth_account import Account
        from hyperliquid.exchange import Exchange
        from hyperliquid.info import Info

        key, account = env.get("HL_AGENT_PRIVATE_KEY"), env.get("HL_ACCOUNT_ADDRESS")
        if not key or not account:
            raise Halt("Faltan HL_AGENT_PRIVATE_KEY o HL_ACCOUNT_ADDRESS en .env")
        wallet = Account.from_key(key)
        if wallet.address.lower() == account.lower():
            raise Halt("La clave de .env es la de la wallet principal. Usa la de la API wallet (agente).")
        self.account = account
        self.info = Info(TESTNET_URL, skip_ws=True)
        self.exchange = Exchange(wallet, TESTNET_URL, account_address=account)
        assert self.exchange.base_url == TESTNET_URL, "solo testnet"
        meta = {a["name"]: a for a in self.info.meta()["universe"]}
        self.sz_decimals = meta[LIMITS.coin]["szDecimals"]

    def user_state(self) -> dict:
        return self.info.user_state(self.account)

    def open_orders(self) -> list:
        return self.info.frontend_open_orders(self.account)

    def mid(self) -> float:
        return float(self.info.all_mids()[LIMITS.coin])

    def user_fills(self) -> list:
        return self.info.user_fills(self.account)

    def market(self, is_buy: bool, sz: float, reduce_only: bool) -> dict:
        px = round_price(self.mid() * (1 + LIMITS.market_slippage if is_buy else 1 - LIMITS.market_slippage),
                         self.sz_decimals)
        return self.exchange.order(LIMITS.coin, is_buy, sz, px, {"limit": {"tif": "Ioc"}},
                                   reduce_only=reduce_only)

    def stop(self, is_buy: bool, sz: float, trigger: float) -> dict:
        trigger = round_price(trigger, self.sz_decimals)
        limit = round_price(trigger * (1 + LIMITS.stop_slippage if is_buy else 1 - LIMITS.stop_slippage),
                            self.sz_decimals)
        return self.exchange.order(LIMITS.coin, is_buy, sz, limit,
                                   {"trigger": {"triggerPx": trigger, "isMarket": True, "tpsl": "sl"}},
                                   reduce_only=True)

    def cancel(self, oid: int) -> dict:
        return self.exchange.cancel(LIMITS.coin, oid)


def read_mainnet_daily(days: int = 120) -> list[Bar]:
    """Velas diarias CERRADAS de BTC en mainnet (solo lectura)."""
    from hyperliquid.info import Info
    info = Info(MAINNET_URL, skip_ws=True)
    end = int(time.time() * 1000)
    raw = info.candles_snapshot(LIMITS.coin, "1d", end - days * DAY_MS, end)
    bars = [Bar(int(c["t"]), float(c["o"]), float(c["h"]), float(c["l"]), float(c["c"]), float(c["v"]))
            for c in raw if int(c["t"]) + DAY_MS <= end]
    bars.sort(key=lambda b: b.t)
    for a, b in zip(bars, bars[1:]):
        if b.t - a.t != DAY_MS:
            raise Halt(f"Hueco en las velas diarias de mainnet: {a.t} -> {b.t}")
    if len(bars) < max(TREND.entry_bars, TREND.atr_period) + 5:
        raise Halt("Muy pocas velas diarias de mainnet")
    return bars


def decide(bars: list[Bar], pos_dir: int):
    atr = atr_wilder(bars, TREND.atr_period)
    i = len(bars) - 1
    return turtle_decision(bars, i, atr[i], TREND, pos_dir), atr[i], bars[i]


# ---------------------------------------------------------------- lectura de respuestas

def _statuses(resp: dict) -> list:
    if not isinstance(resp, dict) or resp.get("status") != "ok":
        raise Halt(f"Respuesta de error del exchange: {resp}")
    return resp["response"]["data"]["statuses"]


def filled(resp: dict) -> tuple[float, float]:
    """(tamaño ejecutado, precio medio) de una IOC; error si no se ejecutó nada."""
    st = _statuses(resp)[0]
    if "filled" not in st:
        raise Halt(f"La orden a mercado no se ejecutó: {st}")
    return float(st["filled"]["totalSz"]), float(st["filled"]["avgPx"])


def resting_oid(resp: dict) -> int:
    st = _statuses(resp)[0]
    if "resting" not in st:
        raise Halt(f"El stop no quedó puesto: {st}")
    return int(st["resting"]["oid"])


def exchange_position(user_state: dict) -> tuple[int, float, float, list[str]]:
    """(dirección, tamaño, precio de entrada, otros activos con posición)."""
    direction, size, entry, others = 0, 0.0, 0.0, []
    for p in user_state.get("assetPositions", []):
        pos = p["position"]
        szi = float(pos["szi"])
        if szi == 0:
            continue
        if pos["coin"] != LIMITS.coin:
            others.append(pos["coin"])
            continue
        direction, size, entry = (1 if szi > 0 else -1), abs(szi), float(pos.get("entryPx") or 0)
    return direction, size, entry, others


def equity_of(user_state: dict) -> float:
    return float(user_state["marginSummary"]["accountValue"])


def bot_equity(st: "State", account_equity: float) -> float:
    """Capital virtual del bot: empieza en `start_capital_usd` y sigue el resultado de la
    cuenta. La cuenta de testnet tiene más fondos; el bot opera como si tuviera 100 USDC.
    Si la cuenta tiene menos que eso, se usa lo que hay."""
    if st.equity_offset is None:
        st.equity_offset = max(0.0, account_equity - LIMITS.start_capital_usd)
    return account_equity - st.equity_offset


# ---------------------------------------------------------------- ciclo diario

class Bot:
    def __init__(self, broker: Broker, bars_reader=read_mainnet_daily, clock=now_utc):
        self.b, self.read_bars, self.clock = broker, bars_reader, clock

    def _count_order(self, st: State) -> None:
        if st.orders_today >= LIMITS.max_orders_per_day:
            raise Halt(f"Límite de órdenes diarias alcanzado ({LIMITS.max_orders_per_day})")
        st.orders_today += 1

    def _new_day(self, st: State, equity: float) -> None:
        today = self.clock().strftime("%Y-%m-%d")
        if st.day != today:
            st.day, st.day_start_equity, st.entries_today, st.orders_today = today, equity, 0, 0

    def reconcile(self, st: State) -> tuple[float, dict]:
        us = self.b.user_state()
        equity = bot_equity(st, equity_of(us))
        direction, size, entry, others = exchange_position(us)
        if others:
            raise Halt(f"Hay posiciones en otros activos: {others}. Un solo trade abierto.")
        if st.position == 0 and direction != 0:
            raise Halt(f"Posición en el exchange ({direction} {size}) que el bot no conoce.")
        if st.position != 0 and direction == 0:
            # Lo normal: saltó el stop. Se apunta con el último fill de BTC.
            fills = [f for f in self.b.user_fills() if f.get("coin") == LIMITS.coin]
            last = fills[0] if fills else {}
            journal({"time_utc": self.clock().isoformat(), "event": "cerrada_en_exchange",
                     "direction": st.position, "size": st.size, "price": last.get("px", ""),
                     "stop": st.stop_px, "equity": equity,
                     "detail": f"probablemente stop; fill {last.get('time', '')}"})
            st.history.append({"entry_time": st.entry_time, "exit_time": self.clock().isoformat(),
                               "direction": st.position, "entry_px": st.entry_px,
                               "exit_px": float(last.get("px", 0) or 0), "reason": "stop"})
            st.position, st.size, st.entry_px, st.stop_px, st.stop_oid = 0, 0.0, 0.0, 0.0, None
        elif st.position != 0:
            if direction != st.position or abs(size - st.size) > 1e-9:
                raise Halt(f"Posición distinta de la esperada: exchange {direction} {size}, "
                           f"bot {st.position} {st.size}")
        orders = self.b.open_orders()
        btc_orders = [o for o in orders if o.get("coin") == LIMITS.coin]
        if st.position == 0 and btc_orders:
            for o in btc_orders:            # stop huérfano de una posición ya cerrada
                self._count_order(st)
                self.b.cancel(int(o["oid"]))
            journal({"time_utc": self.clock().isoformat(), "event": "cancelar_huerfanas",
                     "detail": str([o["oid"] for o in btc_orders])})
        if st.position != 0 and not any(int(o["oid"]) == st.stop_oid for o in btc_orders):
            log.warning("Posición sin stop: se vuelve a poner en %s", st.stop_px)
            self._count_order(st)
            st.stop_oid = resting_oid(self.b.stop(st.position == -1, st.size, st.stop_px))
            journal({"time_utc": self.clock().isoformat(), "event": "stop_repuesto",
                     "direction": st.position, "size": st.size, "stop": st.stop_px})
        return equity, us

    def run(self) -> str:
        if os.path.exists(STOP_FILE):
            return "BLOQUEADO: existe estado/PARADA. Revisa y usa `python bot.py reanudar`."
        st = load_state()
        try:
            equity, _ = self.reconcile(st)
            # Límites de pérdida, antes de reiniciar los contadores del día: el bot corre una vez
            # al día, así que "pérdida diaria" = frente al capital de la ejecución anterior.
            if st.day_start_equity > 0 and equity < st.day_start_equity * (1 - LIMITS.max_daily_loss_pct / 100):
                raise Halt(f"Pérdida diaria > {LIMITS.max_daily_loss_pct} % "
                           f"({equity:.2f} frente a {st.day_start_equity:.2f})")
            st.peak_equity = max(st.peak_equity, equity)
            if equity < st.peak_equity * (1 - LIMITS.max_drawdown_pct / 100):
                raise Halt(f"Drawdown > {LIMITS.max_drawdown_pct} % ({equity:.2f} frente a máximo "
                           f"{st.peak_equity:.2f})")
            self._new_day(st, equity)
            save_state(st)
            bars = self.read_bars()
            last = bars[-1]
            if last.t <= st.last_candle_t:
                return f"Vela {utc_day(last.t)} ya decidida. Posición {st.position}, stop {st.stop_px}."
            dec, atr, bar = decide(bars, st.position)
            msg = [f"Vela {utc_day(last.t)} cierre {bar.c} ATR {atr:.1f}: "
                   f"salida={dec.exit} ({dec.reason}) entrada={dec.entry}"]
            if dec.exit and st.position != 0:
                msg.append(self._close(st, dec.reason, bar))
            if dec.entry:
                msg.append(self._open(st, dec.entry, atr, bar))
            st.last_candle_t = last.t
            save_state(st)
            return "\n".join(msg)
        except Halt as error:
            save_state(st)
            block(str(error))
            raise

    def _close(self, st: State, reason: str, bar: Bar) -> str:
        if st.stop_oid is not None:
            self._count_order(st)
            self.b.cancel(st.stop_oid)
            st.stop_oid = None
        self._count_order(st)
        ref = self.b.mid()
        sz, px = filled(self.b.market(st.position == -1, st.size, reduce_only=True))
        if abs(sz - st.size) > 1e-9:
            raise Halt(f"Cierre parcial: {sz} de {st.size}")
        journal({"time_utc": self.clock().isoformat(), "event": "cierre", "direction": st.position,
                 "size": sz, "price": px, "ref_price": ref,
                 "slippage_pct": round(-st.position * (px / ref - 1) * 100, 4),
                 "candle": utc_day(bar.t), "detail": reason})
        st.history.append({"entry_time": st.entry_time, "exit_time": self.clock().isoformat(),
                           "direction": st.position, "entry_px": st.entry_px, "exit_px": px,
                           "reason": reason})
        st.position, st.size, st.entry_px, st.stop_px = 0, 0.0, 0.0, 0.0
        save_state(st)
        return f"Cerrada a {px} ({reason})"

    def _open(self, st: State, direction: int, atr: float, bar: Bar) -> str:
        if st.position != 0:
            raise Halt("Se intentó abrir con una posición abierta")
        if st.entries_today >= LIMITS.max_entries_per_day:
            raise Halt(f"Límite de entradas diarias ({LIMITS.max_entries_per_day})")
        us = self.b.user_state()
        equity = bot_equity(st, equity_of(us))
        ref = self.b.mid()
        dist = TREND.stop_atr * atr
        qty, notional = position_size(equity, ref, dist, direction)
        qty = round_size(qty, self.b.sz_decimals)
        if qty <= 0 or qty * ref < LIMITS.min_notional_usd:
            journal({"time_utc": self.clock().isoformat(), "event": "entrada_descartada",
                     "direction": direction, "ref_price": ref, "atr": atr, "equity": equity,
                     "candle": utc_day(bar.t), "detail": "por debajo de la orden mínima"})
            return "Entrada descartada: por debajo de la orden mínima"
        self._count_order(st)
        st.entries_today += 1
        sz, px = filled(self.b.market(direction == 1, qty, reduce_only=False))
        st.position, st.size, st.entry_px = direction, sz, px
        st.stop_px = round_price(px - direction * dist, self.b.sz_decimals)
        st.entry_time = self.clock().isoformat()
        save_state(st)
        journal({"time_utc": st.entry_time, "event": "entrada", "direction": direction, "size": sz,
                 "price": px, "ref_price": ref, "slippage_pct": round(direction * (px / ref - 1) * 100, 4),
                 "stop": st.stop_px, "atr": round(atr, 2), "equity": equity, "candle": utc_day(bar.t)})
        try:
            self._count_order(st)
            st.stop_oid = resting_oid(self.b.stop(direction == -1, sz, st.stop_px))
        except Exception as error:
            # Sin stop no se queda abierta: se cierra y se bloquea.
            log.error("No se pudo poner el stop (%s): cerrando", error)
            self.b.market(direction == -1, sz, reduce_only=True)
            st.position, st.size, st.entry_px, st.stop_px = 0, 0.0, 0.0, 0.0
            save_state(st)
            raise Halt(f"Stop rechazado tras la entrada; posición cerrada. {error}")
        save_state(st)
        return f"Abierta {'larga' if direction == 1 else 'corta'} {sz} a {px}, stop {st.stop_px}"


def position_size(equity: float, price: float, dist: float, direction: int) -> tuple[float, float]:
    """La misma función de tamaño que el backtest (riesgo con costes), con topes duros."""
    from backtest import size_position
    cfg = BacktestConfig(initial_equity=equity, risk_per_trade_pct=LIMITS.risk_pct,
                         max_leverage=LIMITS.max_leverage, min_notional_usd=0.0)
    qty, _, _, why = size_position(equity, price, price - direction * dist, cfg)
    if why:
        return 0.0, 0.0
    qty = min(qty, LIMITS.max_notional_usd / price)
    return qty, qty * price


def utc_day(t_ms: int) -> str:
    return datetime.fromtimestamp(t_ms / 1000, timezone.utc).strftime("%Y-%m-%d")


def block(reason: str) -> None:
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(STOP_FILE, "w") as f:
        f.write(f"{now_utc().isoformat()} {reason}\n")
    log.error("BLOQUEADO: %s", reason)


def emergency_stop(broker: Broker) -> str:
    """Cancela todas las órdenes de BTC, cierra la posición y bloquea el bot."""
    block("parada de emergencia manual")
    out = []
    for o in broker.open_orders():
        if o.get("coin") == LIMITS.coin:
            broker.cancel(int(o["oid"]))
            out.append(f"cancelada {o['oid']}")
    direction, size, _, _ = exchange_position(broker.user_state())
    if direction:
        sz, px = filled(broker.market(direction == -1, size, reduce_only=True))
        out.append(f"cerrada {sz} a {px}")
        journal({"time_utc": now_utc().isoformat(), "event": "parada_emergencia",
                 "direction": direction, "size": sz, "price": px})
    st = load_state()
    st.position, st.size, st.entry_px, st.stop_px, st.stop_oid = 0, 0.0, 0.0, 0.0, None
    save_state(st)
    return "; ".join(out) or "sin órdenes ni posición"


# ---------------------------------------------------------------- comparación con el backtest

def compare() -> str:
    """Operaciones del bot frente al backtest con las mismas velas de mainnet."""
    from backtest import max_drawdown  # noqa: F401  (comprueba que el módulo carga)
    from trend import TrendBacktester
    st = load_state()
    if not st.history and st.position == 0:
        return "Aún no hay operaciones del bot."
    bars = read_mainnet_daily(days=400)
    res = TrendBacktester(bars, TREND, BacktestConfig(risk_per_trade_pct=LIMITS.risk_pct)).run()
    first = min([h["entry_time"] for h in st.history] + ([st.entry_time] if st.entry_time else []))
    bt = [t for t in res["trades"] if t.entry_time[:10] >= first[:10]]
    lines = ["BOT (testnet):"]
    for h in st.history:
        lines.append(f"  {h['direction']:+d} {h['entry_time'][:10]} {h['entry_px']} -> "
                     f"{h['exit_time'][:10]} {h['exit_px']} ({h['reason']})")
    if st.position:
        lines.append(f"  {st.position:+d} {st.entry_time[:10]} {st.entry_px} -> abierta (stop {st.stop_px})")
    lines.append("BACKTEST (velas de mainnet, apertura siguiente):")
    for t in bt:
        lines.append(f"  {t.direction} {t.entry_time[:10]} {t.entry_price} -> {t.exit_time[:10]} "
                     f"{t.exit_price} ({t.exit_reason})")
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI

def main() -> None:
    ap = argparse.ArgumentParser(description="Bot de tendencia BTC diario - SOLO TESTNET")
    ap.add_argument("comando", choices=["simular", "estado", "ejecutar", "parar", "reanudar", "comparar"])
    args = ap.parse_args()
    os.makedirs(STATE_DIR, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(LOG_FILE), logging.StreamHandler()])

    if args.comando == "simular":
        st = load_state()
        bars = read_mainnet_daily()
        dec, atr, bar = decide(bars, st.position)
        qty, notional = position_size(100.0, bar.c, TREND.stop_atr * atr, dec.entry or 1)
        print(f"Vela {utc_day(bar.t)} (mainnet): cierre {bar.c}, ATR {atr:.1f}, posición del bot {st.position}")
        print(f"Decisión: salida={dec.exit} ({dec.reason or '-'}), entrada={dec.entry}, señal={dec.signal}")
        print(f"Con 100 USDC: {qty:.5f} BTC (~{notional:.1f} USD), stop a {TREND.stop_atr * atr:.0f} USD")
        return
    if args.comando == "reanudar":
        if os.path.exists(STOP_FILE):
            with open(STOP_FILE) as f:
                print("Motivo del bloqueo:", f.read().strip())
            os.remove(STOP_FILE)
        print("Desbloqueado.")
        return
    if args.comando == "comparar":
        print(compare())
        return

    try:
        broker = Broker(load_env())
        if args.comando == "estado":
            us = broker.user_state()
            st = load_state()
            virt = account = equity_of(us)
            if st.equity_offset is not None:
                virt = account - st.equity_offset
            print(f"Cuenta: {account:.2f} USDC | capital del bot: {virt:.2f} USDC | "
                  f"posición: {exchange_position(us)[:3]}")
            print(f"Órdenes abiertas: {broker.open_orders()}")
            print(f"Estado del bot: {asdict(load_state())}")
            print("BLOQUEADO" if os.path.exists(STOP_FILE) else "Activo")
        elif args.comando == "parar":
            print(emergency_stop(broker))
        else:
            print(Bot(broker).run())
    except Halt as error:
        print(f"PARADO: {error}")
        sys.exit(2)


if __name__ == "__main__":
    main()
