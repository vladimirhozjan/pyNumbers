"""Conditions for highlighting rules and filters.

>>> table["C2:C9"].highlight(Rule(when.greater_than(100), fill="salmon"))
>>> table.filter("B", when.text_contains("Ltd"))

An argument is a number, text, date or timedelta, or a cell of the same table: ``when.greater_than(table["D1"])``.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Literal

Unit = Literal["days", "weeks", "months", "quarters", "years"]
UNITS = {"days": 2, "weeks": 3, "months": 4, "years": 5, "quarters": 8}


@dataclass(frozen=True, slots=True)
class Condition:
    """One test on a cell. Make it with the functions of this module."""

    name: str
    arguments: tuple[Any, ...] = ()
    unit: Unit | None = None
    ago: bool = False
    percent: bool = False

    def __post_init__(self) -> None:
        if self.unit is not None and self.unit not in UNITS:
            raise ValueError(f"a unit is one of {', '.join(UNITS)}, not {self.unit!r}")
        dated = tuple(dt.datetime(a.year, a.month, a.day) if type(a) is dt.date else a for a in self.arguments)
        object.__setattr__(self, "arguments", dated)

    def __repr__(self) -> str:
        parts = [repr(a) for a in self.arguments]
        if self.unit:
            parts.append(repr(self.unit.removesuffix("s") if self.name == "in_this" else self.unit))
        if self.ago:
            parts.append("ago=True")
        if self.percent:
            parts.append("percent=True")
        return f"when.{self.name}({', '.join(parts)})"


# Numbers, durations and dates


def equal(value: Any) -> Condition:
    """The value equals a number, text, date or duration."""
    return Condition("equal", (value,))


def not_equal(value: Any) -> Condition:
    return Condition("not_equal", (value,))


def greater_than(value: Any) -> Condition:
    return Condition("greater_than", (value,))


def at_least(value: Any) -> Condition:
    return Condition("at_least", (value,))


def less_than(value: Any) -> Condition:
    return Condition("less_than", (value,))


def at_most(value: Any) -> Condition:
    return Condition("at_most", (value,))


def between(low: Any, high: Any) -> Condition:
    """From low to high, both included."""
    return Condition("between", (low, high))


def not_between(low: Any, high: Any) -> Condition:
    return Condition("not_between", (low, high))


# Text


def text_begins_with(text: str) -> Condition:
    return Condition("text_begins_with", (text,))


def text_not_begins_with(text: str) -> Condition:
    return Condition("text_not_begins_with", (text,))


def text_not_ends_with(text: str) -> Condition:
    return Condition("text_not_ends_with", (text,))


def text_ends_with(text: str) -> Condition:
    return Condition("text_ends_with", (text,))


def text_contains(text: str) -> Condition:
    return Condition("text_contains", (text,))


def text_lacks(text: str) -> Condition:
    """The text does not contain the given text."""
    return Condition("text_lacks", (text,))


# Dates


def today() -> Condition:
    return Condition("today")


def yesterday() -> Condition:
    return Condition("yesterday")


def tomorrow() -> Condition:
    return Condition("tomorrow")


def before(date: dt.date) -> Condition:
    return Condition("before", (date,))


def after(date: dt.date) -> Condition:
    return Condition("after", (date,))


def in_this(unit: Literal["week", "month", "quarter", "year"]) -> Condition:
    """This week, month, quarter or year: ``in_this("month")``."""
    return Condition("in_this", (), f"{unit}s")  # type: ignore[arg-type]


def in_next(count: int, unit: Unit) -> Condition:
    return Condition("in_next", (count,), unit)


def in_last(count: int, unit: Unit) -> Condition:
    return Condition("in_last", (count,), unit)


def exactly(count: int, unit: Unit, *, ago: bool = False) -> Condition:
    """The date is so far from today: ``exactly(3, "weeks", ago=True)``."""
    return Condition("exactly", (count,), unit, ago)


def sooner_than(count: int, unit: Unit, *, ago: bool = False) -> Condition:
    """The date is before that day: ``sooner_than(3, "weeks", ago=True)`` is before 3 weeks ago."""
    return Condition("sooner_than", (count,), unit, ago)


def later_than(count: int, unit: Unit, *, ago: bool = False) -> Condition:
    """The date is after that day: ``later_than(2, "days")`` is after the day in 2 days."""
    return Condition("later_than", (count,), unit, ago)


def in_range(first: int, last: int, unit: Unit, *, ago: bool = False) -> Condition:
    """The date is from ``first`` to ``last`` units from today: ``in_range(1, 3, "months", ago=True)``."""
    return Condition("in_range", (first, last), unit, ago)


# Checkboxes and signs


def is_true() -> Condition:
    return Condition("is_true")


def is_false() -> Condition:
    return Condition("is_false")


def checked() -> Condition:
    """The cell shows a ticked checkbox."""
    return Condition("checked")


def not_checked() -> Condition:
    """The cell shows an empty checkbox."""
    return Condition("not_checked")


def positive() -> Condition:
    return Condition("positive")


def negative() -> Condition:
    return Condition("negative")


# Any value


def blank() -> Condition:
    return Condition("blank")


def not_blank() -> Condition:
    return Condition("not_blank")


# Filters only: these compare with the whole column


def top(count: int, *, percent: bool = False) -> Condition:
    """The highest values: ``top(3)``, or ``top(10, percent=True)`` for a tenth of them."""
    return Condition("top", (count,), percent=percent)


def bottom(count: int, *, percent: bool = False) -> Condition:
    return Condition("bottom", (count,), percent=percent)


def duplicate() -> Condition:
    """The value stands in the column more than once."""
    return Condition("duplicate")


def unique() -> Condition:
    return Condition("unique")


def above_average() -> Condition:
    return Condition("above_average")


def below_average() -> Condition:
    return Condition("below_average")
