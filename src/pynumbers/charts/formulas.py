"""The formulas with which a chart reads its table."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..coordinates import Area
from ..core import decimal128
from ..core.schema import new
from ..formula.names import Uid
from ..formula.parser import cf_uuid
from ..formula.references import Precedent, precedent_of
from ..formula.render import NODE

# Function that hands cells to a chart. It has no name in the formula editor.
_CHART_DATA = 175
_COLON = NODE["RANGE_BETWEEN_REFERENCES"]


def chart_formula(area: Area | None, table: Uid) -> Any:
    """Return the formula for a block of cells, or for an empty label."""
    formula = new("Formula")
    nodes = formula.tokens.tokens
    if area is None:
        nodes.add(kind=NODE["TEXT"], text="")
    else:
        top, left, bottom, right = area
        _cell(nodes, top, left, table)
        if (top, left) != (bottom, right):
            _cell(nodes, bottom, right, table)
            nodes.add(kind=NODE["RANGE_BETWEEN_REFERENCES"])
    nodes.add(kind=NODE["FUNCTION"], function=_CHART_DATA, argument_count=1)
    return formula


def chart_numbers(numbers: Sequence[float]) -> Any:
    """Return the formula for a list of plain numbers."""
    formula = new("Formula")
    nodes = formula.tokens.tokens
    for number in numbers:
        low, high = decimal128.split(number)
        nodes.add(
            kind=NODE["NUMBER"],
            number=number,
            decimal_low=low,
            decimal_high=high,
        )
    nodes.add(kind=NODE["FUNCTION"], function=_CHART_DATA, argument_count=len(numbers))
    return formula


def chart_reads(formula: Any) -> list[Precedent]:
    """Return the blocks that a chart formula reads; none for plain numbers."""
    found: list[Precedent] = []
    for node in formula.tokens.tokens:
        block = precedent_of(node, 0, 0)
        if block is not None:
            found.append(block)
        elif node.kind == _COLON and len(found) > 1:  # The last two are the corners of one block.
            last, first = found.pop(), found.pop()
            found.append(Precedent(first.table, first.top, first.left, last.bottom, last.right))
    return [block for block in found if block.table is not None]


def _cell(nodes: Any, row: int, column: int, table: Uid) -> None:
    nodes.add(
        kind=NODE["CELL"],
        column={"column": column, "absolute": True},
        row={"row": row, "absolute": True},
        table={"uuid": cf_uuid(table)},
    )


def blocks_of(formula: Any, rows: int, columns: int) -> list[tuple[Area, bool, bool]]:
    """Return the blocks that a chart formula reads, and whether each has whole columns or whole rows."""
    return [
        (
            Area(
                item.top or 0,
                item.left or 0,
                rows - 1 if item.bottom is None else item.bottom,
                columns - 1 if item.right is None else item.right,
            ),
            item.bottom is None,
            item.right is None,
        )
        for item in chart_reads(formula)
    ]


def area_of(formula: Any, rows: int, columns: int) -> tuple[Uid, Area] | None:
    """Return the table and the block that a chart formula reads, header cells included."""
    found = chart_reads(formula)
    if not found:
        return None
    tops = [0 if item.top is None else item.top for item in found]
    lefts = [0 if item.left is None else item.left for item in found]
    bottoms = [rows - 1 if item.bottom is None else item.bottom for item in found]
    rights = [columns - 1 if item.right is None else item.right for item in found]
    return found[0].table, Area(min(tops), min(lefts), max(bottoms), max(rights))
