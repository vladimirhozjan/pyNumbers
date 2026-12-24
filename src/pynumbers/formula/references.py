"""The cells that a formula reads, and how references follow moved rows and columns."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any, NamedTuple

from .functions import FUNCTION_IDS
from .names import Uid
from .render import NODE, WHOLE_COLUMN, WHOLE_ROW, spans, uid_of

_CELL, _RANGE, _FUNCTION = NODE["CELL"], NODE["RANGE"], NODE["FUNCTION"]
_LINKED = NODE["TESTED_CELL"]


class Precedent(NamedTuple):
    """A block of cells that a formula reads. ``None`` on an axis means all of it."""

    table: Uid | None
    top: int | None
    left: int | None
    bottom: int | None
    right: int | None


SPILLED = 337
"""The app gives each cell that another formula fills this function, with that formula's cell as argument."""


def spill_owner(formula: Any) -> tuple[int, int] | None:
    """Return the cell whose formula fills this one, or None for an ordinary formula."""
    nodes = formula.tokens.tokens
    if len(nodes) != 2 or nodes[1].kind != _FUNCTION or nodes[1].function != SPILLED:
        return None
    return nodes[0].row.row, nodes[0].column.column


VOLATILE_TIME = frozenset(FUNCTION_IDS[n] for n in ("NOW", "TODAY") if n in FUNCTION_IDS)
VOLATILE_RANDOM = frozenset(FUNCTION_IDS[n] for n in ("RAND", "RANDBETWEEN", "RANDARRAY") if n in FUNCTION_IDS)


def _table(node: Any) -> Uid | None:
    if not node.HasField("table"):
        return None
    return uid_of(node.table.uuid)


def _bounds(area: Any, axis: str, origin: int, whole: int) -> tuple[int | None, int | None]:
    """Return the first and last index that a range covers on one axis."""
    relative, absolute = spans(area, axis)
    if absolute and absolute[0].first == whole:
        return None, None
    points: list[int] = []
    for items, shift in ((relative, origin), (absolute, 0)):
        for item in items:
            points.append(item.first + shift)
            if item.HasField("last"):
                points.append(item.last + shift)
    return (min(points), max(points)) if points else (None, None)


def precedent_of(node: Any, row: int, column: int) -> Precedent | None:
    """Return what one node of a formula in the given cell reads."""
    kind = node.kind
    if kind == _CELL:
        at_row = at_column = None
        if node.HasField("column"):
            at_column = node.column.column + (0 if node.column.absolute else column)
        if node.HasField("row"):
            at_row = node.row.row + (0 if node.row.absolute else row)
        return Precedent(_table(node), at_row, at_column, at_row, at_column)
    if kind == _RANGE:
        covered = node.range
        left, right = _bounds(covered, "column", column, WHOLE_COLUMN)
        top, bottom = _bounds(covered, "row", row, WHOLE_ROW)
        return Precedent(_table(node), top, left, bottom, right)
    return Precedent(None, row, column, row, column) if kind == _LINKED else None


PLACE_FUNCTIONS = frozenset(
    FUNCTION_IDS[n]
    for n in ("ROW", "COLUMN", "ROWS", "COLUMNS", "AREAS", "OFFSET", "INDEX", "REFERENCE.NAME", "FORMULATEXT")
)
"""Functions that need only the place of their first argument, or find out themselves what to read there."""

_KEEPS_STACK = {
    NODE[n]
    for n in (
        "SPACE_AFTER", "SPACE_BEFORE", "PLUS_SIGN", "MINUS_SIGN", "PERCENT", "SPILLED_RESULT", "LAMBDA",
        "BRANCH_BEGIN", "BRANCH_END", "LAMBDA_BEGIN", "LAMBDA_END", "LET_END",
    )
}  # fmt: skip
_DROPS_ONE = {
    NODE[n]
    for n in (
        "ADD", "SUBTRACT", "MULTIPLY", "DIVIDE", "POWER", "JOIN_TEXT", "EQUAL", "NOT_EQUAL",
        "LESS", "LESS_OR_EQUAL", "GREATER", "GREATER_OR_EQUAL",
        "RANGE_BETWEEN_REFERENCES", "LET_NAME",
    )
}  # fmt: skip


def _only_places(nodes: Any) -> set[int]:
    """Find the references that are the first argument of a place function."""
    found: set[int] = set()
    stack: list[int | None] = []  # For each value: the node, if the value is a reference and nothing else.
    for i, node in enumerate(nodes):
        kind = node.kind
        if kind in _KEEPS_STACK:
            continue
        count = 0
        if kind in _DROPS_ONE:
            stack.pop()
            if kind != NODE["LET_NAME"]:
                stack[-1] = None
            continue
        if kind == _FUNCTION:
            count = node.argument_count
            if count and node.function in PLACE_FUNCTIONS and (first := stack[-count]) is not None:
                found.add(first)
        elif kind == NODE["PARENTHESES"]:
            count = node.field_13
            if count == 1:
                continue
        elif kind == NODE["ARRAY"]:
            count = node.array_columns * node.array_rows
        del stack[len(stack) - count :]
        stack.append(i if kind in (_CELL, _RANGE, _LINKED) else None)
    return found


def precedents(formula: Any, row: int, column: int) -> Iterator[Precedent]:
    """Yield what a formula in the given cell reads."""
    nodes = formula.tokens.tokens
    skipped = _only_places(nodes) if functions_used(formula) & PLACE_FUNCTIONS else ()
    for i, node in enumerate(nodes):
        if i in skipped:
            continue
        found = precedent_of(node, row, column)
        if found is not None:
            yield found


def group_references(formula: Any) -> list[Any]:
    """Return the groups of categories that a formula refers to."""
    kind = NODE["GROUP_VALUE"]
    return [n.group_value.address for n in formula.tokens.tokens if n.kind == kind]


def functions_used(formula: Any) -> set[int]:
    return {n.function for n in formula.tokens.tokens if n.kind == _FUNCTION}


Move = Callable[[int], int | None]
"""Maps an old row or column index to the new one; None if that line is gone."""


def _same(index: int) -> int:
    return index


def _survivors(first: int, last: int, move: Move) -> tuple[int, int] | None:
    """Return where the span from first to last ends up, without the removed lines at its ends."""
    while first <= last and move(first) is None:
        first += 1
    while last >= first and move(last) is None:
        last -= 1
    return (move(first), move(last)) if first <= last else None  # type: ignore[return-value]


def follow(
    formula: Any,
    old: tuple[int, int],
    new: tuple[int, int],
    moves: Callable[[Uid | None], tuple[Move, Move] | None],
) -> bool:
    """Update references after lines moved. Return True if the formula changed.

    ``old`` and ``new`` are the (row, column) of the cell with the formula. ``moves``
    gives the row and column move of a table, or None if that table did not change.
    """
    changed = False
    for node in formula.tokens.tokens:
        kind = node.kind
        if kind not in (_CELL, _RANGE):
            continue
        row_move, column_move = moves(_table(node)) or (_same, _same)
        if row_move is _same and column_move is _same and old == new:
            continue
        axes = (
            (column_move, old[1], new[1], WHOLE_COLUMN),
            (row_move, old[0], new[0], WHOLE_ROW),
        )
        alive = _follow_cell(node, axes) if kind == _CELL else _follow_covered(node, axes)
        if not alive:
            node.Clear()
            node.kind = NODE["MISSING_REFERENCE"]
        changed = True
    return changed


def _follow_cell(node: Any, axes: Any) -> bool:
    for name, value, (move, old, new, _) in zip(("column", "row"), ("column", "row"), axes, strict=True):
        if not node.HasField(name):
            continue
        part = getattr(node, name)
        shift = 0 if part.absolute else 1
        target = move(getattr(part, value) + shift * old)
        if target is None:
            return False
        setattr(part, value, target - shift * new)
    return True


def _follow_covered(node: Any, axes: Any) -> bool:
    covered = node.range
    for name, (move, old, new, whole) in zip(("column", "row"), axes, strict=True):
        relative, absolute = spans(covered, name)
        if absolute and absolute[0].first == whole:
            continue
        ends = [(item, 1) for item in relative] + [(item, 0) for item in absolute]
        if len(ends) == 1:
            item, shift = ends[0]
            last = item.last if item.HasField("last") else item.first
            span = _survivors(item.first + shift * old, last + shift * old, move)
            if span is None:
                return False
            _set_span(item, span[0] - shift * new, span[1] - shift * new)
            continue
        points = sorted(
            ((getattr(item, end) + shift * old, item, end, shift) for item, shift in ends
             for end in ("first", "last") if item.HasField(end)),
            key=lambda p: p[0],
        )  # fmt: skip
        span = _survivors(points[0][0], points[-1][0], move)
        if span is None:
            return False
        for position, item, end, shift in points:
            target = move(position)
            if target is None:
                target = span[0] if position == points[0][0] else span[1]
            setattr(item, end, target - shift * new)
    return True


def _set_span(item: Any, first: int, last: int) -> None:
    item.first = first
    if first == last:
        item.ClearField("last")
    else:
        item.last = last
