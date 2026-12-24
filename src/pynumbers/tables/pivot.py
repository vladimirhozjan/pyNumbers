"""Pivot tables: a table that sums up another one by the values of its columns."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..formula.names import Uid
from . import cellcodec as codec
from .datalist import DataList
from .grid import Grid
from .grouping import GROUPINGS, key, summary_name
from .pivot_build import (
    BY_VALUE,
    DESCENDING,
    NO_TOTALS,
    REPEAT_LABELS,
    build,
    read_uids,
    source_copy,
)
from .pivot_layout import RUNNING, SHOW_AS, Layout, PivotField, PivotValue, ValuesIn, column_title, make_layout

if TYPE_CHECKING:
    from .data import TableData
    from .table import Table


def _source_of(data: TableData) -> TableData | None:
    uid = key(data.store[data.model.pivot].source_table_uuid)
    return next((table for table in data.context.names.tables() if table.uid == uid), None)


def read_layout(data: TableData) -> Layout:
    """Return the fields and values of a pivot table."""
    owner, titles = data.store[data.model.pivot], {}
    for source in (source_copy(data), _source_of(data)):
        # Columns keep their identifier, so a new header in the source gives the new title.
        if source is not None:
            titles |= {key(uid): column_title(source, index) for index, uid in enumerate(source.line_uids(1))}
    listed = data.store[owner.line_options]
    options = {
        key(uid): (flags, key(rule))
        for uid, flags, rule in zip(listed.item_uuids, listed.options, listed.sort_value_uuids, strict=True)
    }
    rules = [key(rule.uuid) for rule in owner.values.summaries]

    def fields(columns: Any) -> tuple[PivotField, ...]:
        found = []
        for column in columns.columns:
            flags, rule = options.get(key(column.uuid), (0, None))
            found.append(
                PivotField(
                    titles[key(column.column_uuid)],
                    GROUPINGS[column.kind],
                    bool(flags & DESCENDING),
                    rules.index(rule) if flags & BY_VALUE and rule in rules else None,
                    not flags & NO_TOTALS,
                    bool(flags & REPEAT_LABELS),
                )
            )
        return tuple(found)

    values = []
    for rule in owner.values.summaries:
        show_as = SHOW_AS[rule.show_as]
        running = titles.get(key(rule.running_column_uuid)) if show_as in RUNNING else None
        values.append(PivotValue(titles[key(rule.column_uuid)], summary_name(rule.function), show_as, running))  # type: ignore[arg-type]
    return Layout(
        fields(owner.rows),
        fields(owner.columns),
        tuple(values),
        "columns" if owner.values_on_columns else "rows",
        not owner.hide_total_row,
        not owner.hide_total_column,
    )


class Pivot:
    """What makes a table a pivot table: ``table.pivot``.

    >>> pivot = sheet.tables.add_pivot("By region", sales, rows=["Region"], values={"Price": "sum"})
    >>> pivot.pivot.result
    >>> pivot.pivot.change(columns=[("Date", "year")])

    Like in the app, a pivot table keeps its content until ``refresh()``.
    """

    __slots__ = ("_data", "_table")

    def __init__(self, table: Table) -> None:
        self._table = table
        self._data: TableData = table._data

    @property
    def _owner(self) -> Any:
        return self._data.store[self._data.model.pivot]

    @property
    def source(self) -> Table:
        """The table that this one sums up."""
        data = _source_of(self._data)
        found = None if data is None else self._table.sheet.document._table_of(data.uid)
        if found is None:
            raise LookupError(f"the source table {self._owner.source_table_name!r} is no longer in the document")
        return found

    @property
    def _layout(self) -> Layout:
        return read_layout(self._data)

    @property
    def rows(self) -> tuple[PivotField, ...]:
        """The fields whose values name the rows, from the outside in."""
        return self._layout.rows

    @property
    def columns(self) -> tuple[PivotField, ...]:
        """The fields whose values name the columns, from the outside in."""
        return self._layout.columns

    @property
    def values(self) -> tuple[PivotValue, ...]:
        """What is summed up."""
        return self._layout.values

    @property
    def values_in(self) -> ValuesIn:
        """Whether several values stand side by side ("columns") or below each other ("rows")."""
        return self._layout.values_in

    @property
    def total_rows(self) -> bool:
        """Whether the grand total rows are shown."""
        return self._layout.total_rows

    @property
    def total_columns(self) -> bool:
        """Whether the grand total columns are shown."""
        return self._layout.total_columns

    @property
    def result(self) -> list[list[Any]]:
        """The table as the app shows it, with its totals: rows of values.

        ``table.values`` holds the same without the totals.
        """
        store, data = self._data.store, self._data
        info = store[data.info]
        summary = store[info.group_rows]
        lines, totals = [], []
        for axis, name in enumerate(("row", "column")):
            own = {key(uid): index for index, uid in enumerate(data.line_uids(axis))}
            extra = {key(uid): index for index, uid in enumerate(read_uids(store[summary.lines], name))}
            hidden = self._hidden_totals(axis)
            view = [key(uid) for uid in read_uids(store[info.shown_lines], name)]
            lines.append([(own.get(uid), extra.get(uid)) for uid in view if uid in own or uid not in hidden])
            totals.append(extra)
        grid = Grid(store, summary.data)
        strings = DataList(store, summary.data.texts.id, "text")

        def value(row: tuple[Any, Any], column: tuple[Any, Any]) -> Any:
            if row[0] is not None and column[0] is not None:
                return data.value(row[0], column[0])
            cell = grid.read(row[1], column[1]) if row[1] is not None and column[1] is not None else None
            if cell is None:
                return None
            return strings[cell.string] if cell.kind == codec.TEXT else data._decoded_value(cell)

        return [[value(row, column) for column in lines[1]] for row in lines[0]]

    def _hidden_totals(self, axis: int) -> set[Uid]:
        """Return the lines with totals that the settings hide."""
        states = self._data.model.hidden_lines.lines
        extent = (states.rows, states.columns)[axis]
        return {key(state.group_uuid) for state in extent.hidden_totals if state.hidden}

    def _build(self, source: Table, layout: Layout) -> None:
        build(self._data, source._data, layout)

    @property
    def has_fields(self) -> bool:
        """False for a pivot table whose fields nobody has chosen yet."""
        layout = self._layout
        return bool(layout.rows or layout.columns or layout.values)

    def refresh(self) -> None:
        """Bring the pivot table up to date with its source, as Refresh Pivot Table does in the app."""
        self._build(self.source, self._layout)

    def change(self, **settings: Any) -> None:
        """Change some of the settings of ``add_pivot``, such as ``rows`` or ``values``, and refresh."""
        now = self._layout
        known = {name: getattr(now, name) for name in Layout.__dataclass_fields__}
        unknown = settings.keys() - known.keys()
        if unknown:
            raise TypeError(f"a pivot table has no setting {', '.join(sorted(unknown))}; it has {', '.join(known)}")
        source = self.source
        self._build(source, make_layout(source, **known | settings))

    def __repr__(self) -> str:
        return f"<Pivot of {self._owner.source_table_name!r}>"
