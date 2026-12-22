from dataclasses import dataclass


@dataclass(frozen=True)
class QuoteSnapshot:
    symbol: str
    price: float | None
    percent_change: float | None
    indicators: dict
