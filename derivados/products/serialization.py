"""Guardar/recuperar productos (parámetros + estado) como dict JSON-serializable."""
from __future__ import annotations

from datetime import date

from core.config import FinancingConfig
from core.models import Direction, OptionType
from products.base import Product
from products.factor import FactorCertificate
from products.knockout import KnockOut
from products.warrant import Warrant


def _fin(f: FinancingConfig) -> dict:
    return {"base_rate": f.base_rate, "issuer_spread": f.issuer_spread}


def to_dict(p: Product) -> dict:
    common = {"ratio": p.ratio, "spread_pct": p.spread_pct, "terminated": p.terminated,
              "settlement_value": p.settlement_value}
    if isinstance(p, KnockOut):
        return {**common, "type": "knockout", "direction": p.direction.value,
                "strike": p.strike, "barrier_buffer_pct": p.barrier_buffer_pct,
                "financing": _fin(p.financing),
                "knockout_date": p.knockout_date.isoformat() if p.knockout_date else None}
    if isinstance(p, FactorCertificate):
        return {**common, "type": "factor", "direction": p.direction.value,
                "leverage": p.leverage, "reference_price": p.reference_price,
                "value": p.value, "reset_threshold": p.reset_threshold,
                "financing": _fin(p.financing), "fee": p.fee}
    if isinstance(p, Warrant):
        return {**common, "type": "warrant", "option": p.option.value, "strike": p.strike,
                "expiry": p.expiry.isoformat(), "implied_vol": p.implied_vol,
                "rate": p.rate, "dividend_yield": p.dividend_yield}
    raise TypeError(f"Producto no soportado: {type(p)}")


def from_dict(d: dict) -> Product:
    kind = d["type"]
    if kind == "knockout":
        p = KnockOut(Direction(d["direction"]), d["strike"], d["ratio"],
                     d["barrier_buffer_pct"], FinancingConfig(**d["financing"]), d["spread_pct"])
        p.knockout_date = date.fromisoformat(d["knockout_date"]) if d["knockout_date"] else None
    elif kind == "factor":
        p = FactorCertificate(Direction(d["direction"]), d["leverage"], d["reference_price"],
                              d["value"], d["reset_threshold"],
                              FinancingConfig(**d["financing"]), d["fee"], d["spread_pct"])
    elif kind == "warrant":
        p = Warrant(OptionType(d["option"]), d["strike"], date.fromisoformat(d["expiry"]),
                    d["implied_vol"], d["ratio"], d["rate"], d["dividend_yield"], d["spread_pct"])
    else:
        raise ValueError(f"Tipo desconocido: {kind}")
    p.terminated = d["terminated"]
    p.settlement_value = d["settlement_value"]
    return p
