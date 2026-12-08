"""Warrant europeo call/put valorado con Black-Scholes (con rentabilidad por dividendo q).

Griegas por unidad de subyacente (sin ratio) en `bs_greeks`; la clase las escala por ratio.
Theta por día natural y vega por 1 punto de volatilidad (0,01).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

from core.config import DAYS_PER_YEAR, DEFAULT_BID_ASK_SPREAD
from core.mathutils import norm_cdf, norm_pdf
from core.models import DailyBar, Event, OptionType
from products.base import Product


@dataclass(frozen=True)
class Greeks:
    delta: float
    gamma: float
    theta_day: float
    vega_pt: float
    rho_pt: float


def _d1_d2(S, K, T, r, sigma, q):
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
    return d1, d1 - sigma * math.sqrt(T)


def bs_price(S: float, K: float, T: float, r: float, sigma: float,
             option: OptionType, q: float = 0.0) -> float:
    option = OptionType(option)
    if T <= 0 or sigma <= 0:
        intrinsic = S - K if option is OptionType.CALL else K - S
        return max(0.0, intrinsic)
    d1, d2 = _d1_d2(S, K, T, r, sigma, q)
    if option is OptionType.CALL:
        return S * math.exp(-q * T) * norm_cdf(d1) - K * math.exp(-r * T) * norm_cdf(d2)
    return K * math.exp(-r * T) * norm_cdf(-d2) - S * math.exp(-q * T) * norm_cdf(-d1)


def bs_greeks(S: float, K: float, T: float, r: float, sigma: float,
              option: OptionType, q: float = 0.0) -> Greeks:
    option = OptionType(option)
    if T <= 0 or sigma <= 0:
        itm = (S > K) if option is OptionType.CALL else (S < K)
        sign = 1 if option is OptionType.CALL else -1
        return Greeks(sign * float(itm), 0.0, 0.0, 0.0, 0.0)
    d1, d2 = _d1_d2(S, K, T, r, sigma, q)
    eq, er = math.exp(-q * T), math.exp(-r * T)
    gamma = eq * norm_pdf(d1) / (S * sigma * math.sqrt(T))
    vega = S * eq * norm_pdf(d1) * math.sqrt(T)
    common = -S * eq * norm_pdf(d1) * sigma / (2 * math.sqrt(T))
    if option is OptionType.CALL:
        delta = eq * norm_cdf(d1)
        theta = common - r * K * er * norm_cdf(d2) + q * S * eq * norm_cdf(d1)
        rho = K * T * er * norm_cdf(d2)
    else:
        delta = -eq * norm_cdf(-d1)
        theta = common + r * K * er * norm_cdf(-d2) - q * S * eq * norm_cdf(-d1)
        rho = -K * T * er * norm_cdf(-d2)
    return Greeks(delta, gamma, theta / DAYS_PER_YEAR, vega / 100, rho / 100)


class Warrant(Product):
    def __init__(self, option: OptionType, strike: float, expiry: date, implied_vol: float,
                 ratio: float = 0.1, rate: float = 0.04, dividend_yield: float = 0.0,
                 spread_pct: float = DEFAULT_BID_ASK_SPREAD):
        super().__init__(ratio, spread_pct)
        if strike <= 0 or implied_vol <= 0:
            raise ValueError("strike y volatilidad deben ser > 0")
        self.option = OptionType(option)
        self.strike = float(strike)
        self.expiry = expiry
        self.implied_vol = implied_vol
        self.rate = rate
        self.dividend_yield = dividend_yield

    def time_to_expiry(self, t: date) -> float:
        return max(0.0, (self.expiry - t).days / DAYS_PER_YEAR)

    def price(self, S: float, t: date | None = None) -> float:
        if self.terminated:
            return self.settlement_value or 0.0
        if t is None:
            raise ValueError("El warrant necesita la fecha de valoración t")
        return self.ratio * bs_price(S, self.strike, self.time_to_expiry(t), self.rate,
                                     self.implied_vol, self.option, self.dividend_yield)

    def greeks(self, S: float, t: date) -> Greeks:
        g = bs_greeks(S, self.strike, self.time_to_expiry(t), self.rate,
                      self.implied_vol, self.option, self.dividend_yield)
        r = self.ratio
        return Greeks(g.delta * r, g.gamma * r, g.theta_day * r, g.vega_pt * r, g.rho_pt * r)

    def is_knocked_out(self, low: float, high: float) -> bool:
        return False   # los warrants no tienen barrera

    def daily_update(self, bar: DailyBar, days_elapsed: int = 1, **kwargs) -> list[Event]:
        if self.terminated or bar.date < self.expiry:
            return []
        intrinsic = (bar.close - self.strike if self.option is OptionType.CALL
                     else self.strike - bar.close)
        self.settlement_value = max(0.0, intrinsic) * self.ratio
        self.terminated = True
        return [Event(bar.date, "expiry",
                      f"Vencimiento: liquidado a {self.settlement_value:.4f}",
                      {"settlement": self.settlement_value})]

    def describe(self) -> str:
        return (f"Warrant {self.option.value} strike {self.strike:.2f} "
                f"vto {self.expiry.isoformat()} IV {self.implied_vol:.0%}")
