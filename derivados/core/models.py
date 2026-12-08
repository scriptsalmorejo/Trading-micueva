"""Estructuras de datos compartidas (sin lógica de negocio)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum


class Direction(str, Enum):
    LONG = "long"
    SHORT = "short"


class OptionType(str, Enum):
    CALL = "call"
    PUT = "put"


@dataclass(frozen=True)
class DailyBar:
    date: date
    open: float
    high: float
    low: float
    close: float

    def __post_init__(self) -> None:
        if not (self.low <= min(self.open, self.close) and self.high >= max(self.open, self.close)):
            raise ValueError(f"Vela incoherente: {self}")


@dataclass
class Event:
    date: date
    kind: str            # "financing", "dividend", "knock_out", "reset", "expiry"
    description: str
    data: dict = field(default_factory=dict)
