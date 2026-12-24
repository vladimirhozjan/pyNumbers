"""Conditions of COUNTIF and its relatives, and how texts are matched."""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from functools import lru_cache
from typing import Any

from .. import values as v
from ..values import Array, CalcError

Test = Callable[[Any], bool]
_SIGN = re.compile(r"\s*(<>|<=|>=|[=<>≠≤≥])?(.*)", re.DOTALL)
_WILD = re.compile(r"~([*?~])|([*?])")


@lru_cache(maxsize=512)
def wildcards(pattern: str) -> re.Pattern[str]:
    """``*`` stands for any text, ``?`` for one character, ``~`` keeps the next one as it is."""
    pieces, at = [], 0
    for found in _WILD.finditer(pattern):
        pieces.append(re.escape(pattern[at : found.start()]))
        pieces.append(re.escape(found[1]) if found[1] else ".*" if found[2] == "*" else ".")
        at = found.end()
    return re.compile("".join(pieces) + re.escape(pattern[at:]), re.IGNORECASE | re.DOTALL)


def equal(wanted: Any, cells: Array, wild: bool = True) -> list[int]:
    """Where a value stands among the cells, for lookups and conditions without a sign."""
    wanted = v.bare(wanted)
    if isinstance(wanted, re.Pattern):
        return _matching(wanted.search, cells)
    if wild and type(wanted) is str and _WILD.search(wanted):
        return _matching(wildcards(wanted).fullmatch, cells)
    return cells.places(wanted)


def _matching(match: Callable[[str], Any], cells: Array) -> list[int]:
    bare = map(v.bare, cells.line)
    return [i for i, value in enumerate(bare) if type(value) is str and match(value) is not None]


def _parsed(text: str) -> Any:
    if text.upper() in ("TRUE", "FALSE"):
        return text.upper() == "TRUE"
    for parse in (v.parse_number, v.parse_duration, v.parse_date):
        found = parse(text)
        if found is not None:
            return found
    return text


def where(conditions: list[tuple[Array, Any]]) -> list[int]:
    """Where all conditions hold, each for its own block. The blocks have the same size."""
    sure, tests = [], []
    for cells, condition in conditions:
        found = _criterion(condition, cells)
        if callable(found):
            tests.append((cells.line, found))
        else:
            sure.append(found)
    sure.sort(key=len)
    kept = list(sure[0]) if sure else list(range(len(conditions[0][0].line)))
    for found in sure[1:]:
        both = set(found)
        kept = [i for i in kept if i in both]
    errors: dict[int, CalcError] = {}
    for line, test in tests:
        still = []
        for i in kept:
            try:
                if test(line[i]):
                    still.append(i)
            except CalcError as error:  # It counts only if the other conditions hold.
                errors[i] = error
                still.append(i)
        kept = still
    for i in kept if errors else ():
        if i in errors:
            raise errors[i]
    return kept


def _criterion(condition: Any, cells: Array) -> list[int] | Test:
    """Read a condition such as ``">3"``, ``"a*"``, a value or a REGEX: the places where it holds, or a test."""
    condition = v.bare(condition)
    if type(condition) is not str:
        return equal(condition, cells)
    found = _SIGN.fullmatch(condition)
    assert found is not None
    sign, text = {"≠": "<>", "≤": "<=", "≥": ">="}.get(found[1], found[1]), found[2]
    if sign in (None, "=", "<>"):
        if not text:
            if sign == "<>":
                return lambda value: value is not None and v.bare(value) != ""
            return lambda value: value is None
        same = equal(_parsed(text), cells)
        if sign != "<>":
            return same
        others = set(same)
        return [i for i in range(len(cells.line)) if i not in others]
    wanted = _parsed(text)
    kind = v.kind_of(wanted)
    against = {"number": "duration", "duration": "number"}.get(kind)
    if against is None or not cells.ranks(against)[0]:
        ranks, places = cells.ranks(kind)
        at = (bisect_left if sign in ("<", ">=") else bisect_right)(ranks, v.RANK(wanted))
        return sorted(places[:at] if sign in ("<", "<=") else places[at:])
    holds: dict[str, Callable[[int], bool]] = {
        "<": lambda o: o < 0, "<=": lambda o: o <= 0, ">": lambda o: o > 0, ">=": lambda o: o >= 0,
    }  # fmt: skip
    test = holds[sign]

    def compare(value: Any) -> bool:
        value = v.bare(value)
        if value is None or isinstance(value, CalcError):
            return False
        found = v.kind_of(value)
        if found != kind:
            if {found, kind} == {"number", "duration"}:
                raise CalcError("numbers and durations cannot be compared")
            return False
        return test(v.order(value, wanted))

    return compare
