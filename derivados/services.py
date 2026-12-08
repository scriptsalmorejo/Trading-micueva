"""Capa de aplicación: une proveedor, base de datos y lógica. La UI solo llama aquí."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from analytics.recommender import Recommendation
from core.config import DEFAULT_BID_ASK_SPREAD, FinancingConfig
from core.models import DailyBar, Direction, OptionType
from data.cache import CachedProvider
from data.fake_provider import FakeProvider, synthetic_bars
from data.provider import DataProvider
from portfolio.db import Repository
from portfolio.replay import ReplayController
from portfolio.simulator import PortfolioSimulator, TradingError
from products.base import Product
from products.factor import FactorCertificate
from products.knockout import KnockOut
from products.warrant import Warrant

BASE_DIR = Path(__file__).resolve().parent
DEMO_TICKERS = ("DEMO", "DEMO-VOL")


@dataclass
class AppContext:
    provider: DataProvider
    repo: Repository
    sim: PortfolioSimulator
    replay: ReplayController


def make_provider(source: str = "yfinance", cache_path: Path | None = None) -> DataProvider:
    if source == "demo":
        return demo_provider()
    from data.yfinance_provider import YFinanceProvider
    return CachedProvider(YFinanceProvider(), str(cache_path or BASE_DIR / "cache.db"))


def make_context(source: str = "yfinance", db_path: Path | None = None,
                 cache_path: Path | None = None) -> AppContext:
    provider = make_provider(source, cache_path)
    default_db = BASE_DIR / ("paper_demo.db" if source == "demo" else "paper.db")
    repo = Repository(str(db_path or default_db))
    sim = PortfolioSimulator(repo, provider)
    return AppContext(provider, repo, sim, ReplayController(sim))


def demo_provider(today: date | None = None) -> FakeProvider:
    """Datos sintéticos (6 años) para usar la app sin conexión."""
    today = today or date.today()
    start = today - timedelta(days=int(365.25 * 6))
    demo = [b for b in synthetic_bars(1600, start, 100, 0.25, 0.08, seed=11) if b.date < today]
    wild = [b for b in synthetic_bars(1600, start, 50, 0.60, 0.0, seed=12) if b.date < today]
    fx = [DailyBar(b.date, 1.10, 1.10, 1.10, 1.10) for b in demo]
    return FakeProvider({"DEMO": demo, "DEMO-VOL": wild, "EURUSD=X": fx},
                        {"DEMO": "USD", "DEMO-VOL": "USD"})


def build_product(kind: str, *, direction: str = "long", strike: float = 0.0,
                  ratio: float = 0.1, buffer_pct: float = 0.0, leverage: float = 2.0,
                  reset_threshold: float | None = None, fee: float = 0.01,
                  option: str = "call", expiry: date | None = None, implied_vol: float = 0.3,
                  financing: FinancingConfig | None = None,
                  spread_pct: float = DEFAULT_BID_ASK_SPREAD) -> Product:
    financing = financing or FinancingConfig()
    if kind == "knockout":
        return KnockOut(Direction(direction), strike, ratio, buffer_pct, financing, spread_pct)
    if kind == "factor":
        # reference_price se fija al precio actual al abrir la posición
        return FactorCertificate(Direction(direction), leverage, 1.0, 10.0, reset_threshold,
                                 financing, fee, spread_pct)
    if kind == "warrant":
        if expiry is None:
            raise ValueError("El warrant necesita fecha de vencimiento")
        return Warrant(OptionType(option), strike, expiry, implied_vol, ratio,
                       financing.base_rate, 0.0, spread_pct)
    raise ValueError(f"Tipo de producto desconocido: {kind}")


def knockout_from_recommendation(rec: Recommendation, ratio: float,
                                 financing: FinancingConfig | None = None,
                                 spread_pct: float = DEFAULT_BID_ASK_SPREAD) -> KnockOut:
    return KnockOut(rec.direction, rec.barrier_today, ratio, 0.0,
                    financing or FinancingConfig(), spread_pct)


def quantity_for_amount(sim: PortfolioSimulator, ticker: str, product: Product,
                        amount_eur: float, on: date) -> int:
    """Nº entero de certificados que caben en el importe (sin contar la comisión)."""
    q = sim.quote(ticker, product, on)
    if q.ask_eur <= 0:
        raise TradingError("Precio no válido")
    return max(0, math.floor(amount_eur / q.ask_eur))
