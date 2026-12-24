"""Functions that make or reshape blocks of values."""

from __future__ import annotations

from collections.abc import Callable
from functools import cmp_to_key
from typing import Any

from .. import values as v
from ..scope import array_of, single, value_of
from ..values import OMITTED, Array, CalcError, attempt
from .logic import as_function
from .registry import function, number, one, truth, whole

Rows = list[list[Any]]


def _turn(rows: Rows) -> Rows:
    return [list(column) for column in zip(*rows, strict=True)]


def _filled(rows: Rows) -> Array:
    if not rows or not rows[0]:
        raise CalcError("nothing is left")
    return Array(rows)


def _padding(pad: Any) -> Any:
    return CalcError("no value") if pad is OMITTED else single(pad)


function("TRANSPOSE", 1, 1)(lambda cells: Array(_turn(array_of(cells).rows)))


@function("SEQUENCE", 1, 4)
def sequence(rows: Any, columns: Any = 1, start: Any = 1, step: Any = 1) -> Array:
    height, width = one(rows, whole, 1), one(columns, whole, 1)
    start, step = v.exact(one(start, number, 1)), v.exact(one(step, number, 1))
    if height < 1 or width < 1:
        raise CalcError("the size must be at least 1")
    return Array([[start + step * (r * width + c) for c in range(width)] for r in range(height)])


# -- order ---------------------------------------------------------------------------------------

_KINDS = {"number": 0, "duration": 1, "date": 2, "text": 3, "truth": 4, "blank": 9}


def _compare(a: Any, b: Any) -> int:
    kinds = _KINDS[v.kind_of(v.bare(a))], _KINDS[v.kind_of(v.bare(b))]
    if kinds[0] != kinds[1]:
        return kinds[0] - kinds[1]
    if kinds[0] == 9:
        return 0
    if kinds[0] == 4:
        return int(v.bare(a)) - int(v.bare(b))
    return v.order(a, b)


def _sorted(rows: Rows, keys: list[tuple[list[Any], int]]) -> Rows:
    """Sort rows by lists of keys; blanks stay at the end in both directions."""

    def compare(i: int, j: int) -> int:
        for values, direction in keys:
            a, b = values[i], values[j]
            for value in (a, b):
                if isinstance(value, CalcError):
                    raise value
            found = _compare(a, b)
            if found:
                return found if a is None or b is None else found * direction
        return 0

    return [rows[i] for i in sorted(range(len(rows)), key=cmp_to_key(compare))]


def _direction(value: Any) -> int:
    value = one(value, whole, 1)
    if value not in (1, -1):
        raise CalcError("the order is 1 or -1")
    return value


@function("SORT", 1, 4)
def sort(cells: Any, by: Any = 1, order: Any = 1, across: Any = False) -> Array:
    rows, across = array_of(cells).rows, one(across, truth, False)
    if across:
        rows = _turn(rows)
    places = [whole(p) for p in array_of(OMITTED if by is OMITTED else by)] if by is not OMITTED else [1]
    if any(not 1 <= p <= len(rows[0]) for p in places):
        raise CalcError("the array has no such row or column")
    orders = list(array_of(1 if order is OMITTED else order))
    keys = [([row[p - 1] for row in rows], _direction(orders[min(i, len(orders) - 1)])) for i, p in enumerate(places)]
    rows = _sorted(rows, keys)
    return Array(_turn(rows) if across else rows)


@function("SORTBY", 2)
def sortby(cells: Any, *rest: Any) -> Array:
    rows, keys, across = array_of(cells).rows, [], False
    for i in range(0, len(rest), 2):
        by = array_of(rest[i])
        across = by.height == 1 and by.width > 1
        values = list(by)
        if len(values) != (len(rows[0]) if across else len(rows)):
            raise CalcError("both ranges must have the same size")
        keys.append((values, _direction(rest[i + 1] if i + 1 < len(rest) else 1)))
    return Array(_turn(_sorted(_turn(rows), keys)) if across else _sorted(rows, keys))


def _identity(value: Any) -> Any:
    value = v.bare(value)
    if isinstance(value, CalcError):
        raise value
    kind = v.kind_of(value)
    return kind, value.casefold() if kind == "text" else v.tidy(value) if kind == "number" else value


@function("UNIQUE", 1, 3)
def unique(cells: Any, across: Any = False, once: Any = False) -> Array:
    rows, across = array_of(cells).rows, one(across, truth, False)
    if across:
        rows = _turn(rows)
    groups: dict[Any, Rows] = {}
    for row in rows:
        groups.setdefault(tuple(map(_identity, row)), []).append(row)
    only = one(once, truth, False)
    kept = [group[0] for group in groups.values() if not only or len(group) == 1]
    if not kept:
        raise CalcError("nothing is left")
    return Array(_turn(kept) if across else kept)


@function("FILTER", 2, 3)
def filter_(cells: Any, test: Any, empty: Any = OMITTED) -> Any:
    rows, tests = array_of(cells).rows, array_of(test)
    across = (tests.height == 1 and tests.width == len(rows[0]) and len(rows) != 1) or (
        tests.height == 1 and tests.width > 1
    )  # fmt: skip
    keep = []
    for value in tests:
        if isinstance(value, CalcError):
            raise value
        keep.append(truth(value))
    if across:
        rows = _turn(rows)
    if len(keep) != len(rows):
        raise CalcError("both ranges must have the same size")
    kept = [row for row, wanted in zip(rows, keep, strict=True) if wanted]
    if not kept:
        if empty is OMITTED:
            raise CalcError("no value passes the filter")
        return empty
    return Array(_turn(kept) if across else kept)


# -- parts ---------------------------------------------------------------------------------------------


def _chosen(cells: Any, places: tuple[Any, ...], across: bool) -> Array:
    rows = array_of(cells).rows
    if across:
        rows = _turn(rows)
    kept = []
    for place in (whole(p) for item in places for p in array_of(item)):
        if not 1 <= abs(place) <= len(rows):
            raise CalcError("the array has no such row or column")
        kept.append(rows[place - 1 if place > 0 else place])
    return Array(_turn(kept) if across else kept)


function("CHOOSEROWS", 2)(lambda cells, *places: _chosen(cells, places, False))
function("CHOOSECOLS", 2)(lambda cells, *places: _chosen(cells, places, True))


def _taken(items: list[Any], count: int | None) -> list[Any]:
    if count is None:
        return items
    if not count or abs(count) > len(items):
        raise CalcError("the array is smaller")
    return items[:count] if count > 0 else items[count:]


def _dropped(items: list[Any], count: int | None) -> list[Any]:
    if not count:
        return items
    return items[count:] if count > 0 else items[:count]


def _cut(name: str, cut: Callable[[list[Any], int | None], list[Any]]) -> None:
    @function(name, 2, 3)
    def run(cells: Any, rows: Any, columns: Any = OMITTED) -> Array:
        down, across = one(rows, whole, None), one(columns, whole, None)
        return _filled([cut(row, across) for row in cut(array_of(cells).rows, down)])


_cut("TAKE", _taken)
_cut("DROP", _dropped)


@function("EXPAND", 2, 4)
def expand(cells: Any, rows: Any, columns: Any = OMITTED, pad: Any = OMITTED) -> Array:
    block, filler = array_of(cells), _padding(pad)
    height, width = one(rows, whole, block.height), one(columns, whole, block.width)
    if height < block.height or width < block.width:
        raise CalcError("the new size is smaller than the array")
    made = [row + [filler] * (width - len(row)) for row in block.rows]
    return Array(made + [[filler] * width for _ in range(height - len(made))])


def _stacked(args: tuple[Any, ...], across: bool) -> Array:
    blocks = [array_of(arg).rows for arg in args]
    if across:
        blocks = [_turn(rows) for rows in blocks]
    width = max(len(rows[0]) for rows in blocks)
    made = [row + [CalcError("no value")] * (width - len(row)) for rows in blocks for row in rows]
    return Array(_turn(made) if across else made)


function("VSTACK", 1)(lambda *args: _stacked(args, False))
function("HSTACK", 1)(lambda *args: _stacked(args, True))


def _flat(cells: Any, ignore: Any, by_column: Any) -> list[Any]:
    """Codes: 0 keeps all, 1 leaves out blanks, 2 errors, 3 both."""
    rows, skip = array_of(cells).rows, one(ignore, whole, 0)
    if not 0 <= skip <= 3:
        raise CalcError("what to ignore is a number from 0 to 3")
    if one(by_column, truth, False):
        rows = _turn(rows)
    found = [
        x for row in rows for x in row
        if not (skip & 1 and x is None) and not (skip & 2 and isinstance(x, CalcError))
    ]  # fmt: skip
    if not found:
        raise CalcError("nothing is left")
    return found


function("TOCOL", 1, 3)(lambda cells, skip=0, down=False: Array([[x] for x in _flat(cells, skip, down)]))
function("TOROW", 1, 3)(lambda cells, skip=0, down=False: Array([_flat(cells, skip, down)]))


def _wrapped(cells: Any, count: Any, pad: Any) -> Rows:
    items, count, filler = list(array_of(cells)), one(count, whole), _padding(pad)
    if count < 1:
        raise CalcError("the size must be at least 1")
    items += [filler] * (-len(items) % count)
    return [items[i : i + count] for i in range(0, len(items), count)]


function("WRAPROWS", 2, 3)(lambda cells, count, pad=OMITTED: Array(_wrapped(cells, count, pad)))
function("WRAPCOLS", 2, 3)(lambda cells, count, pad=OMITTED: Array(_turn(_wrapped(cells, count, pad))))


# -- with a LAMBDA -----------------------------------------------------------------------------------------


def _one_value(call: Callable[..., Any]) -> Callable[..., Any]:
    return lambda *args: single(call(*args))


@function("MAP", 2)
def map_(*args: Any) -> Array:
    call = _one_value(as_function(args[-1]))
    return v.broadcast(call, tuple(array_of(arg) for arg in args[:-1]))


@function("MAKEARRAY", 3, 3)
def makearray(rows: Any, columns: Any, call: Any) -> Array:
    height, width, make = one(rows, whole), one(columns, whole), _one_value(as_function(call))
    if height < 1 or width < 1:
        raise CalcError("the size must be at least 1")
    return Array([[attempt(make, r + 1, c + 1) for c in range(width)] for r in range(height)])


@function("BYROW", 2, 2)
def byrow(cells: Any, call: Any) -> Array:
    make = _one_value(as_function(call))
    return Array([[attempt(make, Array([row]))] for row in array_of(cells).rows])


@function("BYCOL", 2, 2)
def bycol(cells: Any, call: Any) -> Array:
    make = _one_value(as_function(call))
    return Array([[attempt(make, Array([[x] for x in column])) for column in _turn(array_of(cells).rows)]])


@function("REDUCE", 3, 3)
def reduce(start: Any, cells: Any, call: Any) -> Any:
    result, step = value_of(start), as_function(call)
    for value in array_of(cells):
        result = value_of(step(result, value))
    return result


@function("SCAN", 3, 3)
def scan(start: Any, cells: Any, call: Any) -> Array:
    result, step, rows = single(start), _one_value(as_function(call)), []
    for row in array_of(cells).rows:
        rows.append([])
        for value in row:
            result = step(result, value)
            rows[-1].append(result)
    return Array(rows)
