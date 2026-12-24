"""The settings of a pivot table: which columns of the source go where."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal, get_args

from ..coordinates import column_name
from .grouping import GROUPINGS, GroupedBy, Summary

if TYPE_CHECKING:
    from .data import TableData
    from .table import Table

ShowAs = Literal[
    "value",
    "percent_of_total",
    "percent_of_column",
    "percent_of_row",
    "percent_of_parent_column",
    "percent_of_parent_row",
    "running_total",
    "percent_running_total",
    "index",
]
SHOW_AS: tuple[ShowAs, ...] = get_args(ShowAs)
RUNNING = ("running_total", "percent_running_total")
SUMMARY_TITLES = {
    "sum": "Sum",
    "average": "Average",
    "minimum": "Min",
    "maximum": "Max",
    "count": "Count All",
    "count_numbers": "Count",
    "count_unique": "Unique",
    "median": "Median",
    "mode": "Mode",
    "product": "Product",
    "range": "Range",
    "stdev": "STDEV",
    "stdevp": "STDEVP",
    "variance": "VAR",
    "variancep": "VARP",
}
GROUPING_TITLES: dict[GroupedBy, str] = {
    "year": "Year",
    "month": "Year-Month",
    "weekday": "Day of Week",
    "day": "Year-Month-Day",
    "week": "Year-Week",
    "quarter": "Year-Quarter",
    "month_of_year": "Month",
    "quarter_of_year": "Quarter",
}


@dataclass(frozen=True, slots=True)
class PivotField:
    """A column of the source whose values become the rows or columns of a pivot table.

    ``by`` groups dates by a part of them: year, quarter, month, week, day, weekday, month_of_year or
    quarter_of_year. ``sort_by`` sorts by the total of a
    value (its number in ``values``, from 0) instead of by name.
    """

    column: str | int
    by: GroupedBy = "value"
    descending: bool = False
    sort_by: int | None = None
    totals: bool = True
    repeat_labels: bool = False


@dataclass(frozen=True, slots=True)
class PivotValue:
    """A column of the source that a pivot table sums up.

    ``show_as`` turns the summary into a share or a running total. A running total goes on
    over the groups of the field ``running_in``.

    ``show_as``: value, percent_of_total, percent_of_column, percent_of_row, percent_of_parent_column,
    percent_of_parent_row, running_total, percent_running_total or index.
    """

    column: str | int
    summary: Summary = "sum"
    show_as: ShowAs = "value"
    running_in: str | int | None = None


FieldLike = str | int | tuple[str | int, GroupedBy] | PivotField
ValuesLike = Mapping[Any, Summary | Sequence[Summary]] | Iterable[PivotValue]
ValuesIn = Literal["columns", "rows"]


@dataclass(frozen=True, slots=True)
class Layout:
    """All settings of a pivot table."""

    rows: tuple[PivotField, ...] = ()
    columns: tuple[PivotField, ...] = ()
    values: tuple[PivotValue, ...] = ()
    values_in: ValuesIn = "columns"
    total_rows: bool = True
    total_columns: bool = True

    @property
    def has_values_on_rows(self) -> bool:
        return len(self.values) > 1 and self.values_in == "rows"


def make_layout(
    source: Table,
    *,
    rows: Iterable[FieldLike] = (),
    columns: Iterable[FieldLike] = (),
    values: ValuesLike = (),
    values_in: ValuesIn = "columns",
    total_rows: bool = True,
    total_columns: bool = True,
) -> Layout:
    """Check the settings of a pivot table and bring them to one form."""

    def title(column: str | int) -> str:
        return column_title(source._data, source._column(column))

    def field(item: FieldLike) -> PivotField:
        if isinstance(item, tuple):
            item = PivotField(*item)
        elif not isinstance(item, PivotField):
            item = PivotField(item)
        if item.by not in GROUPINGS:
            raise ValueError(f"group by one of {', '.join(GROUPINGS)}")
        return replace(item, column=title(item.column))

    if isinstance(rows, str) or isinstance(columns, str):
        raise TypeError('give the fields as a list: rows=["Region"]')
    across, down = (
        tuple(map(field, fields.items() if isinstance(fields, Mapping) else fields)) for fields in (columns, rows)
    )
    names = [(f.column, f.by) for f in (*down, *across)]
    if len(set(names)) < len(names):
        raise ValueError("a field can be used only once, in rows or in columns")
    if isinstance(values, Mapping):
        pairs = [(c, s) for c, listed in values.items() for s in ([listed] if isinstance(listed, str) else listed)]
        values = [PivotValue(column, summary) for column, summary in pairs]
    checked = []
    for value in values:
        if not isinstance(value, PivotValue):
            raise TypeError(f"give the values with a summary: values={{{value!r}: 'sum'}}")
        if value.summary not in SUMMARY_TITLES:
            raise ValueError(f"the summary of a value is one of {', '.join(SUMMARY_TITLES)}")
        if value.show_as not in SHOW_AS:
            raise ValueError(f"show a value as one of {', '.join(SHOW_AS)}")
        running = None
        if value.show_as in RUNNING:
            fields = [f.column for f in (*down, *across)]
            running = title(value.running_in) if value.running_in is not None else next(iter(fields), None)
            if running not in fields:
                raise ValueError("a running total needs running_in: a field in the rows or columns")
        checked.append(replace(value, column=title(value.column), running_in=running))
    for item in (*down, *across):
        if item.sort_by is not None and not 0 <= item.sort_by < len(checked):
            raise ValueError(f"sort_by is the number of a value, from 0 to {len(checked) - 1}")
    if values_in not in ("columns", "rows"):
        raise ValueError('values_in is "columns" or "rows"')
    if not (down or across or checked):
        raise ValueError("a pivot table needs rows, columns or values")
    return Layout(down, across, tuple(checked), values_in, total_rows, total_columns)


def column_title(data: TableData, column: int) -> str:
    """Return the header text of a column, or its letter if it has none."""
    rows = data.model.header_row_count
    value = data.value(rows - 1, column) if rows else None
    return str(value) if value is not None and value != "" else column_name(column)
