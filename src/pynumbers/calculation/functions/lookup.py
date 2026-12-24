"""Finding values, and references as values."""

from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from itertools import pairwise
from typing import Any

from ...coordinates import column_name
from .. import values as v
from ..scope import Reference, Scope, Union, array_of, overlap, single, value_of
from ..values import OMITTED, Array, CalcError
from .criteria import equal
from .registry import Optional, function, lazy, one, scalar, text, truth, whole

_MISSING = "the value was not found"


def _nearest(wanted: Any, cells: Array, side: int, last: bool = True) -> int:
    """Index of the largest value not above (side -1) or the smallest not below (side 1)."""
    ranks, places = cells.ranks(v.kind_of(v.bare(wanted)))
    rank = v.RANK(wanted)
    at = bisect_right(ranks, rank) - 1 if side < 0 else bisect_left(ranks, rank)
    if not 0 <= at < len(ranks):
        raise CalcError(_MISSING)
    return places[bisect_right(ranks, ranks[at]) - 1 if last else bisect_left(ranks, ranks[at])]


def _exactly(wanted: Any, cells: Array, wild: bool, backwards: bool = False) -> int:
    found = equal(wanted, cells, wild)
    if not found:
        raise CalcError(_MISSING)
    return found[-1 if backwards else 0]


def _wanted(value: Any) -> Any:
    value = single(value)
    return 0 if value is None or value is OMITTED else value


def _part(block: Any, row: int, column: int) -> Any:
    """One item of a reference (as a reference) or of an array."""
    if type(block) is Reference:
        return block.part(row, column, 1, 1)
    value = block.rows[row][column]
    if isinstance(value, CalcError):
        raise value
    return value


def _block(value: Any) -> Any:
    return value if type(value) is Reference else array_of(value)


def _edge(block: Any, across: bool) -> Array:
    """The first row or the first column."""
    if type(block) is Reference:
        return block.part(0, 0, *((1, block.width) if across else (block.height, 1))).array()
    return Array(block.rows[:1] if across else [row[:1] for row in block.rows])


def _table_lookup(across: bool) -> Callable[..., Any]:
    def run(wanted: Any, cells: Any, place: Any, close: Any = True) -> Any:
        block = _block(cells)
        place = one(place, whole)
        if not 1 <= place <= (block.height if across else block.width):
            raise CalcError("the table has no such row or column")
        line = _edge(block, across)
        near = one(close, truth, True)

        def find(value: Any) -> Any:
            at = _nearest(_wanted(value), line, -1) if near else _exactly(_wanted(value), line, True)
            return _part(block, place - 1, at) if across else _part(block, at, place - 1)

        value = value_of(wanted)
        return value.map(lambda item: value_of(find(item))) if type(value) is Array else find(value)

    return run


function("VLOOKUP", 3, 4)(_table_lookup(False))
function("HLOOKUP", 3, 4)(_table_lookup(True))


def _line(value: Any, full: bool = False) -> Array:
    cells = array_of(value, full)
    if cells.height != 1 and cells.width != 1:
        raise CalcError("one row or one column is needed")
    return cells


@function("LOOKUP", 2, 3)
def lookup(wanted: Any, cells: Any, results: Any = OMITTED) -> Any:
    block = _block(cells)
    if results is not OMITTED:
        values = _line(results, full=True).line
        at = _nearest(_wanted(wanted), _line(block, full=True), -1)
        if at >= len(values):
            raise CalcError(_MISSING)
        return values[at]
    if block.width > block.height:
        return _part(block, block.height - 1, _nearest(_wanted(wanted), _edge(block, True), -1))
    return _part(block, _nearest(_wanted(wanted), _edge(block, False), -1), block.width - 1)


@function("MATCH", 2, 3)
def match(wanted: Any, cells: Any, method: Any = 1) -> Any:
    block, method = _block(cells), one(method, whole, 1)
    if type(block) is Reference and block.whole_columns:  # The header counts, the footer does not.
        block = block.part(0, 0, block.cells.body[2] + 1, block.width)
    values = _line(block, full=True)

    def find(value: Any) -> int:
        value = _wanted(value)
        return 1 + (_exactly(value, values, True) if method == 0 else _nearest(value, values, -1 if method > 0 else 1))

    wanted = value_of(wanted)
    return wanted.map(find) if type(wanted) is Array else find(wanted)


def _ways(match_type: Any, search_type: Any) -> tuple[int, int]:
    ways = one(match_type, whole, 0), one(search_type, whole, 1)
    if ways[0] not in (-1, 0, 1, 2) or ways[1] not in (-2, -1, 1, 2):
        raise CalcError("there is no such way to search")
    return ways


def _search(wanted: Any, values: Array, match_type: int, search_type: int) -> int:
    if abs(search_type) == 2:
        return _halving(wanted, values.line, match_type, search_type > 0)
    try:
        return _exactly(wanted, values, match_type == 2, search_type < 0)
    except CalcError:
        if match_type not in (-1, 1):
            raise
    return _nearest(wanted, values, match_type, last=search_type < 0)


def _halving(wanted: Any, values: list[Any], match_type: int, rising: bool) -> int:
    """Search a sorted row or column by halves; the result is meaningless if it is not sorted."""
    low, high = 0, len(values) - 1
    while low <= high:
        middle = (low + high) // 2
        found = v.order(values[middle], wanted) * (1 if rising else -1)
        if found == 0:
            return middle
        if found < 0:
            low = middle + 1
        else:
            high = middle - 1
    at = {-1: high if rising else low, 1: low if rising else high}.get(match_type, -1)
    if not 0 <= at < len(values):
        raise CalcError(_MISSING)
    return at


@lazy("XLOOKUP", 3, 6)
def xlookup(scope: Scope, *codes: Callable[[Scope], Any]) -> Any:
    args = [code(scope) if i != 3 else code for i, code in enumerate(codes)] + [OMITTED] * (6 - len(codes))
    wanted, cells, results, missing, match_type, search_type = args
    values, answers = array_of(cells), array_of(results)
    upright = values.width == 1
    if len(_line(values).line) != (answers.height if upright else answers.width):
        raise CalcError("both ranges must have the same size")
    ways = _ways(match_type, search_type)

    def find(value: Any) -> Any:
        try:
            at = _search(_wanted(value), values, *ways)
        except CalcError:
            if missing is OMITTED:
                raise
            return missing(scope)
        found = Array([answers.rows[at]] if upright else [[row[at]] for row in answers.rows])
        return single(found) if found.height == found.width == 1 else found

    wanted = value_of(wanted)
    return wanted.map(lambda item: single(find(item))) if type(wanted) is Array else find(wanted)


@function("XMATCH", 2, 4)
def xmatch(wanted: Any, cells: Any, match_type: Any = 0, search_type: Any = 1) -> Any:
    line, ways = _line(cells), _ways(match_type, search_type)

    def find(value: Any) -> int:
        return _search(_wanted(value), line, *ways) + 1

    wanted = value_of(wanted)
    return wanted.map(find) if type(wanted) is Array else find(wanted)


@function("INDEX", 2, 4)
def index(cells: Any, row: Any, column: Any = OMITTED, area: Any = 1) -> Any:
    if type(cells) is Union:
        at = one(area, whole, 1)
        if not 1 <= at <= len(cells.parts):
            raise CalcError("there is no such range")
        cells = cells.parts[at - 1]
    block = _block(cells)
    down, across = one(row, whole, 0), one(column, whole, 0)
    if column is OMITTED and block.height == 1:
        down, across = 1, down
    elif column is OMITTED and block.width == 1:
        across = 1
    if not (0 <= down <= block.height and 0 <= across <= block.width):
        raise CalcError("the range has no such row or column")
    if down and across:
        return _part(block, down - 1, across - 1)
    top, height = (down - 1, 1) if down else (0, block.height)
    left, width = (across - 1, 1) if across else (0, block.width)
    if type(block) is Reference:
        return block.part(top, left, height, width)
    return Array([row[left : left + width] for row in block.rows[top : top + height]])


@function("@", 1, 1, scope=True)
def nearest_cell(scope: Scope, cells: Any) -> Any:
    """The cell of a range in the row or column of the formula. Without one, the whole range."""
    if type(cells) is not Reference:
        return array_of(cells).rows[0][0]
    row = 0 if cells.height == 1 else scope.row - cells.top
    column = 0 if cells.width == 1 else scope.column - cells.left
    inside = 0 <= row < cells.height and 0 <= column < cells.width
    return cells.part(row, column, 1, 1) if inside else cells


@function("INDIRECT", 1, 2, scope=True)
def indirect(scope: Scope, address: Any, style: Any = True) -> Any:
    source = one(address, text)
    if not one(style, truth, True):
        source = _from_r1c1(source, scope)
    return scope.book.refer(source, scope)


def _from_r1c1(source: str, scope: Scope) -> str:
    def turn(found: re.Match[str]) -> str:
        row = int(found[2] or 0) + scope.row + 1 if found[1] or not found[2] else int(found[2])
        column = int(found[4] or 0) + scope.column if found[3] or not found[4] else int(found[4]) - 1
        if row < 1 or column < 0:
            raise CalcError("the reference is outside the table")
        return f"{column_name(column)}{row}"

    return re.sub(r"\bR(\[)?(-?\d+)?\]?C(\[)?(-?\d+)?\]?", turn, source)


def reference(value: Any) -> Reference:
    if type(value) is not Reference:
        raise CalcError("a reference is needed")
    return value


@function("OFFSET", 3, 5)
def offset(base: Any, down: Any, across: Any, rows: Any = OMITTED, columns: Any = OMITTED) -> Reference:
    base = reference(base)
    down, across = one(down, whole, 0), one(across, whole, 0)
    height, width = one(rows, whole, base.height), one(columns, whole, base.width)
    if height < 1 or width < 1:
        raise CalcError("the size must be at least 1")
    moved = base.part(down, across, height, width)
    moved.whole_columns = base.whole_columns and down == 0 and height == base.height
    moved.whole_rows = base.whole_rows and across == 0 and width == base.width
    return moved


@function("ROW", 0, 1, scope=True)
def row_(scope: Scope, cells: Any = OMITTED) -> Any:
    if cells is OMITTED:
        return scope.row + 1
    cells = reference(cells)
    return cells.top + 1 if cells.height == 1 else Array([[r + 1] for r in range(cells.top, cells.bottom + 1)])


@function("COLUMN", 0, 1, scope=True)
def column_(scope: Scope, cells: Any = OMITTED) -> Any:
    if cells is OMITTED:
        return scope.column + 1
    cells = reference(cells)
    return cells.left + 1 if cells.width == 1 else Array([[c + 1 for c in range(cells.left, cells.right + 1)]])


def _size(axis: int) -> Callable[..., int]:
    def run(cells: Any, without_headers: Any = False) -> int:
        block = _block(cells)
        if type(block) is Reference and one(without_headers, truth, False):
            body = block.cells.body
            first, last = (block.top, block.bottom) if axis == 0 else (block.left, block.right)
            return max(min(last, body[2 + axis]) - max(first, body[axis]) + 1, 0)
        return block.height if axis == 0 else block.width

    return run


function("ROWS", 1, 2)(_size(0))
function("COLUMNS", 1, 2)(_size(1))
function("AREAS", 1, 1)(lambda cells: len(cells.parts) if type(cells) is Union else 1 if reference(cells) else 0)


@scalar("ADDRESS", whole, whole, Optional(whole, 1), Optional(truth, True), Optional(text, ""))
def address(row: int, column: int, kind: int, letters: bool, table: str) -> str:
    if row < 1 or column < 1 or not 1 <= kind <= 4:
        raise CalcError("there is no such cell")
    fixed_row, fixed_column = kind in (1, 2), kind in (1, 3)
    if letters:
        name = f"{'$' * fixed_column}{column_name(column - 1)}{'$' * fixed_row}{row}"
    else:
        name = f"R{row if fixed_row else f'[{row}]'}C{column if fixed_column else f'[{column}]'}"
    return f"{table}::{name}" if table else name


@function("INTERSECT.RANGES", 1)
def intersect_ranges(*args: Any) -> Reference:
    found = reference(args[0])
    for other in args[1:]:
        found = overlap(found, reference(other))
    return found


@function("UNION.RANGES", 2)
def union_ranges(_compact: Any, *args: Any) -> Any:
    parts: list[Reference] = []
    for arg in args:
        parts += arg.parts if type(arg) is Union else [reference(arg)]
    first = parts[0]
    same_columns = all(p.cells is first.cells and (p.left, p.right) == (first.left, first.right) for p in parts)
    ordered = sorted(parts, key=lambda p: p.top)
    if same_columns and all(a.bottom + 1 >= b.top for a, b in pairwise(ordered)):
        return Reference(first.cells, ordered[0].top, first.left, max(p.bottom for p in parts), first.right)
    return Union(parts)


@function("FORMULATEXT", 1, 1, scope=True)
def formulatext(scope: Scope, cells: Any) -> str:
    cells = reference(cells)
    found = scope.book.formula(cells.cells, cells.top, cells.left)
    if found is None:
        raise CalcError("the cell has no formula")
    return found


@function("REFERENCE.NAME", 1, 3, scope=True)
def reference_name(scope: Scope, cells: Any, detail: Any = 0, style: Any = 0) -> str:
    cells, detail, style = reference(cells), one(detail, whole, 0), one(style, whole, 0)
    if detail not in (0, 1, 2) or style not in (0, 1):
        raise CalcError("REFERENCE.NAME has no such style")
    name = scope.book.label(cells, plain=style == 1)
    table = scope.book.table_name(cells.cells, detail) if detail else ""
    return f"{table}::{name}" if table else name


@function("HYPERLINK", 1, 2)
def hyperlink(url: Any, shown: Any = OMITTED) -> Any:
    shown = single(shown)
    return one(url, text) if shown is OMITTED else shown


@function("GETPIVOTDATA", 2, scope=True)
def getpivotdata(scope: Scope, field: Any, cell: Any, *names: Any) -> Any:
    cells = reference(cell).cells
    if not cells.is_pivot:
        raise CalcError("the cell is not in a pivot table")
    if len(names) % 2:
        raise CalcError("each field needs an item")
    items = [(text(single(name)), single(item)) for name, item in zip(names[::2], names[1::2], strict=True)]
    return scope.book.pivot_value(cells, text(single(field)), items)
