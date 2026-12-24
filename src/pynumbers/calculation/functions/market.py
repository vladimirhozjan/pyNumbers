"""Prices of stocks and currency rates. The library asks no service for them: the caller gives them."""

from __future__ import annotations

import datetime as dt
from typing import Any

from ...core.locales import current, decimals_of
from ...formats import Currency, Format, Number, Percentage
from .. import values as v
from ..scope import Scope, single
from ..values import OMITTED, CalcError, Shown
from .registry import function, text, whole

STOCK_FACTS = (
    "price", "name", "change", "percent change", "open", "high", "low", "market cap", "volume", "yield",
    "1-year target", "52-week high", "52-week low", "ask price", "ask size", "avg. 3-month volume", "beta",
    "bid price", "bid size", "currency", "annual dividend", "eps", "exchange", "p/e ratio", "previous close", "symbol",
)  # fmt: skip
RATE_FACTS = (
    "price", "name", "change", "percent change", "open", "high", "low", "52-week high", "52-week low", "ask price",
    "bid price",
)  # fmt: skip
STOCK_DAY_FACTS = ("close", "open", "high", "low", "volume")
RATE_DAY_FACTS = ("close", "open", "high", "low")
_TEXTS = {"name", "currency", "exchange", "symbol"}
_SHARES = {"percent change", "yield"}
_COUNTS = {"volume", "ask size", "bid size", "avg. 3-month volume"}
_PLAIN = {"beta", "p/e ratio"}


def _fact(value: Any, names: tuple[str, ...]) -> str:
    """Return which fact is meant: by its name, its number or, left out, the first."""
    value = single(value)
    if value is OMITTED or value is None:
        return names[0]
    if type(value) is str:
        if value.casefold() not in names:
            raise CalcError(f"there is no “{value}”: use one of {', '.join(names)}")
        return value.casefold()
    number = whole(value)
    if not 0 <= number < len(names):
        raise CalcError(f"the number must be from 0 to {len(names) - 1}")
    return names[number]


def _shown(value: Any, fact: str, currency: str) -> Any:
    if value is None:
        raise CalcError("there is no such data")
    if fact in _TEXTS:
        return str(value)
    form: Format = Currency(currency, decimals=decimals_of(currency), thousands=False)
    if fact in _SHARES:
        form = Percentage(decimals=2, thousands=True)
    elif fact in _COUNTS or fact in _PLAIN:
        form = Number(decimals=2 if fact in _PLAIN else 0, thousands=True)
    return Shown(v.decimal(value), form)


def _day(value: Any) -> dt.date:
    return v.to_date(single(value)).date()


def _code(value: Any) -> str:
    code = text(single(value)).upper()
    if len(code) != 3 or not code.isalpha():
        raise CalcError(f"“{code}” is not the code of a currency")
    return code


def _stock(scope: Scope, symbol: Any, fact: str, day: dt.date | None) -> Any:
    symbol = text(single(symbol)).upper()
    facts = scope.book.market.stock(symbol, day)
    if fact == "symbol":
        return symbol
    return _shown(facts.get(fact), fact, facts.get("currency") or current().currency)


def _rate(scope: Scope, one: Any, other: Any, fact: str, day: dt.date | None) -> Any:
    one, other = _code(one), _code(other)
    if fact == "name":
        return f"{one}/{other}"
    facts = {} if one == other else scope.book.market.rate(one, other, day)
    return _shown(1 if one == other and fact in ("price", "close") else facts.get(fact), fact, other)


@function("STOCK", 1, 2, scope=True)
def stock(scope: Scope, symbol: Any, fact: Any = OMITTED) -> Any:
    return _stock(scope, symbol, _fact(fact, STOCK_FACTS), None)


@function("STOCKH", 3, 3, scope=True)
def stockh(scope: Scope, symbol: Any, fact: Any, day: Any) -> Any:
    return _stock(scope, symbol, _fact(fact, STOCK_DAY_FACTS), _day(day))


@function("CURRENCY", 2, 3, scope=True)
def currency(scope: Scope, one: Any, other: Any, fact: Any = OMITTED) -> Any:
    return _rate(scope, one, other, _fact(fact, RATE_FACTS), None)


@function("CURRENCYH", 4, 4, scope=True)
def currencyh(scope: Scope, one: Any, other: Any, fact: Any, day: Any) -> Any:
    return _rate(scope, one, other, _fact(fact, RATE_DAY_FACTS), _day(day))


@function("CURRENCYCONVERT", 1, 2, scope=True)
def currencyconvert(scope: Scope, amount: Any, target: Any = OMITTED) -> Any:
    amount, target = single(amount), single(target)
    target = current().currency if target is OMITTED or target is None else _code(target)
    form = v.format_of(amount) if type(amount) is not str else v.money_in(amount)
    source = form.code if isinstance(form, Currency) else current().currency
    rate = v.bare(_rate(scope, source, target, "price", None))
    return Shown(
        v.exact(v.to_number(amount)) * v.exact(rate), Currency(target, decimals=decimals_of(target), thousands=True)
    )
