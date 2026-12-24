"""Questions about a value."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

from .. import values as v
from ..scope import Scope, single, value_of
from ..values import OMITTED, Array, CalcError
from .registry import anything, as_is, function, lazy, number, scalar


@lazy("ISERROR", 1, 1)
def iserror(scope: Scope, code: Callable[[Scope], Any]) -> Any:
    try:
        value = value_of(code(scope))
    except CalcError:
        return True
    if type(value) is Array:
        return Array([[isinstance(item, CalcError) for item in row] for row in value.rows])
    return False


@function("ISBLANK", 1, 1)
def isblank(value: Any) -> bool:
    value = single(value)
    return value is None or value is OMITTED


def _kind(names: str, *kinds: str) -> None:
    def test(value: Any) -> bool:
        return v.kind_of(value) in kinds

    @lazy(names, 1, 1)
    def ask(scope: Scope, code: Callable[[Scope], Any]) -> Any:
        try:
            value = value_of(code(scope))
        except CalcError:
            return False
        return value.map(lambda item: test(anything(item))) if type(value) is Array else test(anything(value))


_kind("ISTEXT", "text")
_kind("ISNUMBER", "number", "duration")
_kind("ISDATE", "date")
_kind("ISNUMBERORDATE", "number", "duration", "date")


def _parity(rest: int) -> Callable[[Any], bool]:
    def test(value: Any) -> bool:
        value = v.tidy(value)
        return value == value.to_integral_value() and value % 2 in (rest, -rest)

    return test


scalar("ISEVEN", number)(_parity(0))
scalar("ISODD", number)(_parity(1))


@scalar("STRIPDURATION", as_is)
def stripduration(value: Any) -> Any:
    span = v.parse_duration(value) if type(value) is str else v.bare(value)
    return v.in_unit(span, "days") if type(span) is dt.timedelta else value
