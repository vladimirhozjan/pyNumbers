"""TRUE, FALSE and choices."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from .. import values as v
from ..scope import Lambda, Scope, each, single, value_of
from ..values import OMITTED, Array, CalcError, broadcast
from .registry import function, lazy, scalar, truth

Code = Callable[[Scope], Any]


def _choose(condition: Any, scope: Scope, yes: Code, no: Code | None) -> Any:
    """IF: only the branch that is needed is calculated, except with an array of conditions."""
    if type(condition) is Array:
        branches = (value_of(yes(scope)), value_of(no(scope)) if no else False)
        return broadcast(lambda c, a, b: a if truth(c) else b, (condition, *branches))
    if truth(condition):
        return yes(scope)
    return no(scope) if no else False


@lazy("IF", 2, 3)
def if_(scope: Scope, condition: Code, yes: Code, no: Code | None = None) -> Any:
    return _choose(value_of(condition(scope)), scope, yes, no)


@lazy("IFERROR", 2, 2)
def iferror(scope: Scope, value: Code, other: Code) -> Any:
    try:
        found = value_of(value(scope))
    except CalcError:
        return other(scope)
    if type(found) is Array:
        return _patch(found, value_of(other(scope)))
    return found


def _patch(found: Array, spare: Any) -> Array:
    pick = spare.rows if type(spare) is Array else None
    return Array(
        [
            [(pick[r][c] if pick else spare) if isinstance(value, CalcError) else value for c, value in enumerate(row)]
            for r, row in enumerate(found.rows)
        ]
    )


@lazy("IFS", 2)
def ifs(scope: Scope, *codes: Code) -> Any:
    if len(codes) % 2:
        raise CalcError("IFS needs pairs of a condition and a value")
    for condition, value in zip(codes[::2], codes[1::2], strict=True):
        if truth(single(condition(scope))):
            return value(scope)
    raise CalcError("no condition of IFS is true")


@lazy("SWITCH", 3)
def switch(scope: Scope, subject: Code, *codes: Code) -> Any:
    value = single(subject(scope))
    for at in range(0, len(codes) - 1, 2):
        if v.equal(value, single(codes[at](scope))):
            return codes[at + 1](scope)
    if len(codes) % 2:
        return codes[-1](scope)
    raise CalcError("no value of SWITCH matches")


@lazy("CHOOSE", 2)
def choose(scope: Scope, index: Code, *codes: Code) -> Any:
    at = v.to_whole(single(index(scope)))
    if not 1 <= at <= len(codes):
        raise CalcError("CHOOSE has no such item")
    return codes[at - 1](scope)


def _truths(args: tuple[Any, ...]) -> list[bool]:
    found = []
    for value, from_range in each(args):
        if isinstance(value, CalcError):
            raise value
        if from_range and v.kind_of(v.bare(value)) in ("text", "blank", "date"):
            continue
        found.append(truth(value))
    if not found:
        raise CalcError("there is no TRUE or FALSE among the values")
    return found


def _logical(name: str, combine: Callable[[Iterable[bool]], bool]) -> None:
    function(name, 1)(lambda *args: combine(_truths(args)))


_logical("AND", all)
_logical("OR", any)
_logical("XOR", lambda found: sum(found) % 2 == 1)
scalar("NOT", truth)(lambda value: not value)
function("TRUE", 0, 0)(lambda: True)
function("FALSE", 0, 0)(lambda: False)


# -- LAMBDA and its helpers ----------------------------------------------------------------


def as_function(value: Any) -> Lambda:
    if type(value) is not Lambda:
        raise CalcError("a LAMBDA is needed")
    return value


@function("LAMBDA.APPLY", 1)
def lambda_apply(*args: Any) -> Any:
    return as_function(args[-1])(*args[:-1])


@function("ISOMITTED", 1, 1)
def isomitted(value: Any) -> bool:
    return value is OMITTED
