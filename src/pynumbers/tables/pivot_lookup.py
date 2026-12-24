"""What the function GETPIVOTDATA finds in a pivot table."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from ..calculation.summary import summary_of
from ..calculation.values import CalcError, Shown, decimal, parse_date, same_key
from ..formats import Percentage
from .grouping import Read, group_value
from .pivot import read_layout
from .pivot_build import Check, shown_value, source_copy
from .pivot_layout import SUMMARY_TITLES, PivotField, PivotValue, column_title

if TYPE_CHECKING:
    from .data import TableData


def pivot_value(pivot: TableData, read: Read, title: str, items: list[tuple[str, Any]]) -> Any:
    """Return a value of a pivot table for the group that the items name, or for all.

    ``read`` gives the cells of the copy of the source that the pivot table keeps.
    """
    layout, source = read_layout(pivot), source_copy(pivot)
    number = next((n for n, value in enumerate(layout.values) if title.casefold() in _titles(value)), None)
    if number is None:
        raise CalcError(f"the pivot table has no value “{title}”")
    wanted = {name.casefold(): _check(item) for name, item in items}
    unknown = wanted.keys() - {field.column.casefold() for field in (*layout.rows, *layout.columns)}
    if unknown:
        raise CalcError(f"the pivot table has no field “{min(unknown)}”")

    columns = {column_title(source, index).casefold(): index for index in reversed(range(source.columns))}
    every = range(source.model.header_row_count, source.rows)

    def rows_of(fields: Iterable[PivotField], checks: list[Check]) -> set[int]:
        rows = set(every)
        for field, fits in zip(fields, checks, strict=False):
            column = columns[field.column.casefold()]
            rows = {row for row in rows if fits(group_value(source.value(row, column), field.by))}
        return rows

    down, across = _path(layout.rows, wanted), _path(layout.columns, wanted)
    below, beside = rows_of(layout.rows, down), rows_of(layout.columns, across)
    if not below or not beside or len(down) + len(across) < len(items):
        raise CalcError("the pivot table has no such group")
    value = layout.values[number]
    if value.show_as != "value":
        shown = shown_value(pivot, layout, number, down, across)
        is_share = value.show_as.startswith("percent")
        return Shown(decimal(shown or 0), Percentage(2)) if is_share else shown
    column = columns[value.column.casefold()]
    rows = sorted(below & beside)
    return summary_of([read(row, column) for row in rows], value.summary) if rows else 0


def _titles(value: PivotValue) -> tuple[str, str]:
    name = {"minimum": "Minimum", "maximum": "Maximum"}.get(value.summary) or SUMMARY_TITLES[value.summary]
    return value.column.casefold(), f"{value.column} ({name})".casefold()


def _path(fields: Iterable[PivotField], wanted: dict[str, Check]) -> list[Check]:
    """Return the checks for the groups from the outside in. A group counts only inside all those around it."""
    found: dict[str, Check] = {}
    for field in fields:
        name = field.column.casefold()
        if name not in wanted or name in found:
            break
        found[name] = wanted[name]
    return list(found.values())


def _check(wanted: Any) -> Check:
    """Return a check of the value of a group. A text also stands for the date that it names."""
    same, day = same_key(wanted), parse_date(wanted) if type(wanted) is str else None
    return lambda value: same_key(value) == same or (day is not None and value == day)
