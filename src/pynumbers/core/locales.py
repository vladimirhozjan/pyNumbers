"""How a language spells dates, numbers and amounts of money.

The app calculates in the language of the document: ``speaking(name)`` makes it the
:func:`current` one for as long as values turn into texts and back.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache
from importlib.resources import files
from typing import Any, NamedTuple

_FALLBACK = "en"
_FIELDS = re.compile(r"'([^']*)'|MMM|MM|M|dd|d|y|HH|H|hh|h|mm|a|B")


class Locale(NamedTuple):
    moment: str
    """Pattern of a day and a time."""
    short: str
    """Pattern of a day as short as possible."""
    months: list[list[str]]
    """In a date, on their own, and short."""
    days: list[list[str]]
    """From Sunday on: whole and short."""
    halves: list[str]
    marks: list[str]
    """Between whole part and decimals, between thousands, the minus, the digit zero and the sign of percent."""
    money: list[str]
    """Code of the currency, pattern of an amount, decimals, digits before the first group, pattern below zero,
    and that pattern in accounting."""
    share: str
    """Pattern of a percentage."""
    symbols: dict[str, str]
    """Currencies with another symbol than in English."""
    words: list[Any]
    """TRUE, FALSE and the units of a duration: letters, one, several."""

    @property
    def decimal_mark(self) -> str:
        return self.marks[0]

    @property
    def group_mark(self) -> str:
        return self.marks[1]

    @property
    def minus(self) -> str:
        return self.marks[2]

    @property
    def currency(self) -> str:
        return self.money[0]

    @property
    def short_date(self) -> str:
        """Pattern in which formulas join a date to a text."""
        return self.short.replace("y", "yyyy") if self.short.startswith("y/") or self.short[:2] == "y-" else self.short

    @property
    def order(self) -> str:
        """Order of the parts of a date: ``mdy``, ``dmy`` or ``ymd``."""
        return "".join(dict.fromkeys(letter for letter in self.short.lower() if letter in "dmy"))

    def date(self, moment: dt.datetime) -> str:
        """Return the day and the time, as the app shows a date without a format."""
        hour = moment.hour % 12 or 12
        half = self.halves[moment.hour >= 12]
        fields = {
            "MMM": self.months[2][moment.month - 1],
            "MM": f"{moment.month:02}",
            "M": str(moment.month),
            "dd": f"{moment.day:02}",
            "d": str(moment.day),
            "y": str(moment.year),
            "HH": f"{moment.hour:02}",
            "H": str(moment.hour),
            "hh": f"{hour:02}",
            "h": str(hour),
            "mm": f"{moment.minute:02}",
            "a": half,
            "B": half,
        }
        spelled = _FIELDS.sub(lambda m: m[1] if m[1] is not None else self.digits(fields[m[0]]), self.moment)
        return spelled.replace("''", "'")

    def number(self, value: float) -> str:
        """Return a number with all its digits, at most 15, and without groups."""
        whole, _, fraction = f"{abs(value):.15g}".partition(".")
        if "e" in whole or "e" in fraction:
            whole, _, fraction = f"{abs(value):.20f}".rstrip("0").partition(".")
        text = self.digits(whole + (self.decimal_mark + fraction if fraction else ""))
        return (self.minus if value < 0 else "") + text

    def digits(self, text: str) -> str:
        """Write a text with the digits of the language."""
        zero = self.marks[3]
        if zero == "0":
            return text
        return "".join(chr(ord(zero) + int(c)) if c in "0123456789" else c for c in text)


@cache
def _table() -> dict[str, dict]:
    return json.loads((files("pynumbers.core") / "data/locales.json").read_text("utf-8"))


@cache
def _decimals() -> dict[str, int]:
    return {known["money"][0]: int(known["money"][2]) for known in _table()["locales"].values() if "money" in known}


def decimals_of(currency: str) -> int:
    """Return how many decimals amounts in a currency have where it is used."""
    return _decimals().get(currency, 2)


def is_known(name: str) -> bool:
    """Whether a name such as ``sl``, ``sl_SI`` or ``zh_Hant_TW`` has a language that exists."""
    parts = re.fullmatch(r"([a-z]{2,3})([_-][A-Z][a-z]{3})?([_-](?:[A-Z]{2}|\d{3}))?(@.*)?", name)
    return parts is not None and parts[1] in _table()["locales"]


def _nearest(table: dict[str, Any], name: str) -> Any:
    parts = name.split("_")
    return next((table["_".join(parts[:n])] for n in range(len(parts), 0, -1) if "_".join(parts[:n]) in table), None)


@cache
def locale(name: str) -> Locale:
    """Return a locale such as ``sl_SI``. An unknown one is spelled like its language."""
    table, name = _table(), name.replace("-", "_").split("@")[0]
    known = table["locales"]
    if name not in known and "_" in name:  # zh_CN stands for zh_Hans_CN.
        start, end = name.split("_")[0] + "_", "_" + name.split("_")[-1]
        whole = next((other for other in known if other.startswith(start) and other.endswith(end)), name)
    else:
        whole = name
    language = known.get(name.split("_")[0]) or known[_FALLBACK]
    facts = language | (_nearest(known, whole) or {})
    return Locale(**facts, words=_nearest(table["words"], name) or table["words"][_FALLBACK])


_spoken: ContextVar[str] = ContextVar("locale", default="en_US")


def spoken() -> str:
    """Return the name of the current locale."""
    return _spoken.get()


def current() -> Locale:
    """Return the locale in which values turn into texts now."""
    return locale(_spoken.get())


@contextmanager
def speaking(name: str) -> Iterator[None]:
    """Turn values into texts and back as in a locale."""
    token = _spoken.set(name or "en_US")
    try:
        yield
    finally:
        _spoken.reset(token)
