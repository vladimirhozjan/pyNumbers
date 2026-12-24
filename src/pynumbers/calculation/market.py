"""Prices of stocks and currency rates that the caller gives to the calculation."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from typing import Any

from .values import NeedsApp

Facts = Mapping[str, Any]
"""What is known of a stock or a rate, by the names that the functions use: ``{"price": 342.43, "currency": "USD"}``."""
Stocks = Mapping[str, float | Facts] | Callable[[str, dt.date | None], float | Facts | None]
Rates = Mapping[tuple[str, str], float | Facts] | Callable[[str, str, dt.date | None], float | Facts | None]


def _facts(value: Any, day: dt.date | None) -> Facts:
    if value is None or isinstance(value, Mapping):
        return value or {}
    return {"price" if day is None else "close": value}


class Market:
    """Answers the functions STOCK, STOCKH, CURRENCY, CURRENCYH and CURRENCYCONVERT."""

    def __init__(self, stocks: Stocks | None = None, rates: Rates | None = None) -> None:
        self._stocks, self._rates = stocks, rates

    def stock(self, symbol: str, day: dt.date | None) -> Facts:
        if callable(self._stocks):
            return _facts(self._stocks(symbol, day), day)
        if day is None and self._stocks and symbol in self._stocks:
            return _facts(self._stocks[symbol], None)
        raise NeedsApp(f"the price of {symbol}{_on(day)}")

    def rate(self, one: str, other: str, day: dt.date | None) -> Facts:
        if callable(self._rates):
            return _facts(self._rates(one, other, day), day)
        if day is None and self._rates:
            if (one, other) in self._rates:
                return _facts(self._rates[one, other], None)
            back = _facts(self._rates.get((other, one)), None).get("price")
            if back:
                return {"price": 1 / back}
        raise NeedsApp(f"the rate of {one} to {other}{_on(day)}")


def _on(day: dt.date | None) -> str:
    return "" if day is None else f" on {day}"
