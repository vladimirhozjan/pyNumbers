"""How functions are declared.

``@scalar`` takes single values, each converted as its parameter says; given a range or an
array it works on every value. ``@function`` takes the arguments as they are. ``@lazy``
calculates its arguments itself.
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from importlib.resources import files
from typing import Any, NamedTuple

from .. import values as v
from ..scope import Scope, value_of
from ..values import OMITTED, Array, CalcError, broadcast

Code = Callable[[Scope], Any]
Maker = Callable[[str, list[Code], Callable[[Code], Code]], Code]
FUNCTIONS: dict[str, Maker] = {}
"""Function name → what makes its code from the code of the arguments."""


_RULES: dict[str, tuple[str, ...]] = {
    name: tuple(rules.split())
    for name, rules in json.loads(files(__package__).joinpath("arguments.json").read_text("utf-8")).items()
}
"""What the app does with special values of each argument: it refuses an amount of money (c), a duration (d)
or TRUE and FALSE (b), or it gives the format of the argument to the result (f), as money also in a cell (m)."""


class Optional(NamedTuple):
    """A parameter that may be left out."""

    convert: Callable[[Any], Any]
    default: Any


number, real, whole, text, truth, date, duration = (
    v.to_number, v.to_real, v.to_whole, v.to_text, v.to_truth, v.to_date, v.to_duration,
)  # fmt: skip


def anything(value: Any) -> Any:
    return v.bare(value)


def as_is(value: Any) -> Any:
    """Keep the format that the value brings along."""
    return value


def _check(name: str, count: int, least: int, most: int | None) -> CalcError | None:
    if least <= count and (most is None or count <= most):
        return None
    return CalcError(f"{name} got {count} argument{'' if count == 1 else 's'}")


def _refuse(error: CalcError) -> Code:
    def run(_scope: Scope) -> Any:
        raise error

    return run


_ORDINARY = {int, float, v.Decimal, str, type(None), v.Omitted}


def _inspect(values: tuple[Any, ...], rules: tuple[str, ...]) -> Any:
    """Refuse arguments that the app refuses, and return the format for the result."""
    form, fades = None, False
    for value, rule in zip(values, rules, strict=False):
        own = v.format_of(value)
        if "b" in rule and type(value) is bool:
            raise CalcError("a number is needed, not TRUE or FALSE")
        if "c" in rule and isinstance(own, v.Currency):
            raise CalcError("a number is needed, not an amount of money")
        if "d" in rule and type(v.bare(value)) is dt.timedelta:
            raise CalcError("a number is needed, not a duration")
        if "f" in rule and own is not None and type(value) is not v.Money:
            form, fades = v.merged(form, own), fades or "m" not in rule
    return form, fades


def scalar(names: str, *params: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Declare a function of single values under one or more names."""
    kinds = [p.convert if isinstance(p, Optional) else p for p in params]
    defaults = [p.default if isinstance(p, Optional) else OMITTED for p in params]
    least = sum(not isinstance(p, Optional) for p in params)

    def decorate(function: Callable[..., Any]) -> Callable[..., Any]:
        def convert(value: Any, index: int) -> Any:
            if value is OMITTED and defaults[index] is not OMITTED:
                return defaults[index]
            return kinds[index](value)

        def make(name: str, args: list[Code], reader: Callable[[Code], Code]) -> Code:
            wrong = _check(name, len(args), least, len(kinds))
            if wrong:
                return _refuse(wrong)
            readers = [reader(arg) for arg in args]
            rest = tuple(defaults[len(args) :])

            rules = _RULES.get(name)

            def one(*values: Any) -> Any:
                form = _inspect(values, rules) if rules and not _ORDINARY.issuperset(map(type, values)) else None
                result = function(*(convert(value, i) for i, value in enumerate(values)), *rest)
                return v.with_format(result, *form) if form and type(result) in v.NUMBERS else result

            def run(scope: Scope) -> Any:
                values = tuple([read(scope) for read in readers])
                for value in values:
                    if type(value) is Array:
                        return broadcast(one, values)
                return one(*values)

            return run

        for name in names.split():
            FUNCTIONS[name] = make
        return function

    return decorate


def function(
    names: str, least: int = 0, most: int | None = None, *, scope: bool = False
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Declare a function that takes references and arrays as they are."""

    def decorate(function: Callable[..., Any]) -> Callable[..., Any]:
        def make(name: str, args: list[Code], _reader: Callable[[Code], Code]) -> Code:
            wrong = _check(name, len(args), least, most)
            if wrong:
                return _refuse(wrong)
            if scope:
                return lambda place: function(place, *[arg(place) for arg in args])
            return lambda place: function(*[arg(place) for arg in args])

        for name in names.split():
            FUNCTIONS[name] = make
        return function

    return decorate


def lazy(names: str, least: int = 0, most: int | None = None) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Declare a function that gets the scope and its arguments uncalculated."""

    def decorate(function: Callable[..., Any]) -> Callable[..., Any]:
        def make(name: str, args: list[Code], _reader: Callable[[Code], Code]) -> Code:
            wrong = _check(name, len(args), least, most)
            return _refuse(wrong) if wrong else lambda place: function(place, *args)

        for name in names.split():
            FUNCTIONS[name] = make
        return function

    return decorate


def one(value: Any, convert: Callable[[Any], Any] = anything, default: Any = OMITTED) -> Any:
    """Convert an argument of ``@function`` that must be a single value."""
    from ..scope import single

    value = single(value_of(value))
    if value is OMITTED and default is not OMITTED:
        return default
    return convert(value)
