"""Builds the content of a pivot table: groups, cells, formulas and their graph.

The app keeps a copy of the source and groups it by all row and column fields, by the row
fields alone and by every step between. Each cell is a formula that points to one group. The
app calculates them; the values written here are the same, so other programs can read them.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NamedTuple

from ..coordinates import Area, column_name
from ..core import decimal128
from ..core.schema import new
from ..core.store import new_uuid
from ..engine import PIVOT_SOURCE_KIND, WATCHER_KIND, owner_uid
from ..errors import FormulaError
from ..formula.functions import FUNCTION_IDS
from ..formula.names import Uid
from ..formula.parser import area_formula, cf_uuid
from ..formula.references import Precedent
from ..formula.render import NODE
from ..seed import new_table
from ..values import to_seconds
from . import cellcodec as codec
from .cellcodec import CellData
from .datalist import DataList
from .grid import Grid
from .grouping import (
    GROUPINGS,
    PLAIN_NUMBER,
    ROOT,
    SUMMARIES,
    Group,
    Path,
    date_pattern,
    graph_cell,
    key,
    make_uuid,
    name_groups,
    split,
    store_groups,
    summarize,
    summary_formula,
    write_uids,
)
from .pivot_layout import (
    GROUPING_TITLES,
    RUNNING,
    SHOW_AS,
    SUMMARY_TITLES,
    Layout,
    PivotField,
    PivotValue,
    column_title,
)

if TYPE_CHECKING:
    from .data import TableData

_SUMMARY_KIND, _SOURCE_KIND = 9, 17
# Owners of the groups, counted from the copy of the source.
_FIRST_SET, _FIRST_EXTRA_SET = 205, 215
# Bits of the options that the app keeps for a field.
NO_TOTALS, REPEAT_LABELS, BY_VALUE, DESCENDING = 1, 2, 4, 8
# Lines of a pivot table that belong to no group.
_NAME_ROW = {"low": 7020584489200346977, "high": 33618058189956461}
_NAME_COLUMN = {"low": 7020584489200346977, "high": 30521769021629805}
_NO_SUMMARY = {
    "column_uuid": {"low": 0, "high": 0},
    "level": 0,
    "function": 1,
    "show_as": 0,
    "uuid": {"low": 8026294666921012581, "high": 28263313199022444},
}
_PERCENT = {"kind": 258, "decimals": 2, "negative_style": 0, "thousands_separator": False}
_PERCENT_FLAGS = {
    "field_1": 0,
    "field_2": 0,
    "field_3": 0,
    "field_4": 0,
    "in_pivot": True,
}
_GRAND_TOTAL = "Grand Total"
_BLANK = "(blank)"

Check = Callable[[Any], bool]


# -- groups ------------------------------------------------------------------------------


def grouped_rows(data: TableData, fields: Iterable[PivotField]) -> Group:
    """Group the rows of the source by some fields, in the natural order of the values."""
    titles = {column_title(data, index): index for index in reversed(range(data.columns))}
    root = Group(None, list(range(data.model.header_row_count, data.rows)))
    split(data.value, root, [(titles[str(f.column)], f.by) for f in fields])
    for group in root.walk():
        group.groups.sort(key=_natural)
    name_groups(root, data.context.group_ids)
    return root


def _natural(group: Group) -> tuple[Any, ...]:
    """Sort numbers before dates, texts and empty values."""
    value = group.value
    if value is None:
        return (4, 0)
    if isinstance(value, bool):
        return (3, value)
    if isinstance(value, (int, float)):
        return (0, value)
    if isinstance(value, dt.date):
        return (1, to_seconds(value))
    return (2, str(value).casefold(), str(value))


def _uuid_of(uid: Uid) -> Any:
    return make_uuid({"low": uid[0], "high": uid[1]})


def line_uid(group: Group, number: int) -> Any:
    """Return the identifier of the line for a group and one of several values."""
    base = group.uid or make_uuid(ROOT)
    return make_uuid({"low": base.low, "high": (base.high + (number << 57)) & 0xFFFFFFFFFFFFFFFF})


class _GroupSet:
    """The source grouped by some fields: one ``Grouping``."""

    def __init__(self, data: TableData, kind: int, fields: Sequence[PivotField]) -> None:
        self.owner = owner_uid(data.uid, kind)
        self.kind = kind
        self.fields = tuple(fields)
        self.root = grouped_rows(data, fields)
        self.record: Any = None
        self.groups: dict[Path, Group] = {}
        self._index(self.root, ())

    def _index(self, group: Group, path: Path) -> None:
        self.groups[path] = group
        for item in group.groups:
            self._index(item, (*path, item.name))


class _Line(NamedTuple):
    """A row or column below the headers."""

    path: tuple[Group, ...]  # the groups on the way here; fewer than fields for a total
    names: Path
    value: int  # the number of the value it shows, if values are on this axis
    uid: Any
    is_total: bool


class _Axis:
    """The lines of one axis, in the order that the reader sees."""

    def __init__(self, tree: Group, fields: Sequence[PivotField], values: int, order: Any) -> None:
        self.fields = tuple(fields)
        self.lines: list[_Line] = []
        self.group_uids: list[Any] = []
        self.values = values
        self._siblings: dict[Path, list[str]] = {}
        self._walk(tree, (), (), order)
        self._places = {(line.names, line.value): line for line in self.lines}

    def _walk(self, group: Group, path: tuple[Group, ...], names: Path, order: Any) -> None:
        depth = len(path)
        is_total = depth < len(self.fields)
        if is_total:
            order(group.groups, self.fields[depth], names)
            self._siblings[names] = [g.name for g in group.groups]
            for item in group.groups:
                self._walk(item, (*path, item), (*names, item.name), order)
        self.group_uids.append(line_uid(group, 0))
        self.lines += [_Line(path, names, n, line_uid(group, n), is_total) for n in range(self.values)]

    def before(self, line: _Line, field: str) -> _Line | None:
        """Return the line that a running total over a field goes on from."""
        depth = next((i for i, f in enumerate(self.fields) if f.column == field), len(line.names))
        if depth >= len(line.names):
            return None
        head, tail = line.names[:depth], line.names[depth + 1 :]
        siblings = self._siblings[head]
        for name in reversed(siblings[: siblings.index(line.names[depth])]):
            found = self._places.get(((*head, name, *tail), line.value))
            if found is not None:
                return found
        return None


# -- the source copy -----------------------------------------------------------------------


def source_copy(data: TableData) -> TableData:
    """Return the copy of the source that a pivot table keeps."""
    return type(data)(data.context, data.info, data.store[data.info].pivot_source_table.id)


def read_uids(record: Any, name: str) -> list[Any]:
    uids = getattr(record, f"{name}_uuids")
    return [uids[i] for i in getattr(record, f"{name}_order")]


def _copy_source(pivot: TableData, source: TableData) -> TableData:
    """Give the pivot table a new copy of the values in its source."""
    store, engine = pivot.store, pivot.context.engine
    info = store.edit(pivot.info)
    old = info.pivot_source_table.id
    info.ClearField("pivot_source_table")
    if old:
        store.drop(old)
        engine.remove_table(pivot.uid, first=PIVOT_SOURCE_KIND)
    made = new_table(
        pivot.context, info.placement.parent.id, f"{source.model.name} as Pivot Source Table", pivot=pivot.uid
    )
    info.pivot_source_table.id = store[made].table.id
    store.drop(made)
    data = source_copy(pivot)
    model = data.edit_model()
    model.header_row_count = source.model.header_row_count
    data.start(1, 1)
    model.row_count, model.column_count = source.rows - source.model.footer_row_count, source.columns
    data.set_line_uids(0, source.line_uids(0)[: data.rows])
    data.set_line_uids(1, source.line_uids(1))
    data.borders.resize(data.rows, data.columns)

    keep_text, formats = data.list("string").acquire, data.list("format")
    known: dict[int, Any] = {}
    kinds: dict[int, int] = {}
    for row, cells in source.grid.rows.items():
        if row >= data.rows:
            continue
        for column in cells:
            cell = source.grid.read(row, column)
            if cell.kind == codec.EMPTY:
                if cell.formula is not None:
                    raise FormulaError(
                        f"the source has formulas without values, such as {column_name(column)}{row + 1}: "
                        "let the app calculate them first, with pynumbers.app.recalculate"
                    )
                continue
            copy = CellData()
            copy.kind, copy.decimal, copy.double, copy.seconds = cell.kind, cell.decimal, cell.double, cell.seconds
            if cell.kind in (codec.TEXT, codec.RICH_TEXT):
                copy.kind, copy.string = codec.TEXT, keep_text(str(source.value(row, column)))
            for slot in codec.FORMAT_SLOTS:
                number = getattr(cell, slot)
                if number is not None:
                    if number not in known:
                        known[number] = source.list("format")[number]
                    setattr(copy, slot, formats.acquire(known[number]))
            copy.format_kind = cell.format_kind
            data.grid.put(row, column, copy)
            if row >= model.header_row_count:
                kinds.setdefault(column, copy.kind)
    del model.column_value_kinds[:]
    model.column_value_kinds.extend(kinds.get(column, codec.TEXT) for column in range(data.columns))
    data.changed = True
    data.flush()
    engine.write(data.uid, [], size=(data.rows, data.columns), headers=(model.header_row_count, 0))
    return data


# -- the cells -----------------------------------------------------------------------------


@dataclass(slots=True)
class _Shown:
    """The content of a calculated cell."""

    value: Any
    formula: _Formula
    is_percent: bool
    before: tuple[_Line, _Line] | None  # the cell that a running total goes on from


class _Formula:
    """A formula in the making, and the groups it reads."""

    def __init__(self, cells: _Cells, number: int) -> None:
        self.record = new("Formula")
        self.places: list[tuple[_GroupSet, Path]] = []
        self._cells = cells
        self._number = number

    def step(self, name: str, **parts: Any) -> None:
        self.record.tokens.tokens.add(kind=NODE[name], **parts)

    def call(self, function: str, arguments: int) -> None:
        self.step("FUNCTION", function=FUNCTION_IDS[function], argument_count=arguments)

    def summary(self, place: tuple[_GroupSet, Path]) -> Any:
        """Point to the summary of a group and return its value."""
        groups, path = place
        cells, value = self._cells, self._cells.layout.values[self._number]
        rule = _Rule(cells.column_uid(value), SUMMARIES[value.summary])
        uid = groups.groups[path].uid or make_uuid(ROOT)
        made = summary_formula(_uuid_of(groups.owner), rule, uid, len(path))
        self.record.tokens.tokens.extend(made.tokens.tokens)
        self.places.append(place)
        return cells.summary(place, self._number)

    def product(self, *places: tuple[_GroupSet, Path]) -> Any:
        first, second = (self.summary(place) for place in places)
        self.step("MULTIPLY")
        self.step("PARENTHESES", field_13=1)
        return None if first is None or second is None else first * second

    def shown_cell(self, row: Any, column: Any) -> None:
        """Point to another cell of the pivot table, as the reader sees it."""
        begin, end = (
            ("first_row", "first_column"),
            ("last_row", "last_column"),
        )
        area_ = {
            "column": {"uuid": column},
            "row": {"uuid": row},
            "in_pivot": True,
            "field_4": 4,
            "field_5": 1,
        }
        self.step(
            "CELL_IN_PIVOT_BY_UUID",
            table={"uuid": cf_uuid(self._cells.table)},
            absolute=dict.fromkeys(begin + end, True),
            area_by_uuid={"area": area_, "absolute": dict.fromkeys(begin + end, False)},
            absolute_first=dict.fromkeys(begin, True) | dict.fromkeys(end, False),
        )


class _Rule(NamedTuple):
    column_uuid: Any
    function: int


class _Cells:
    """Works out the calculated cells, with the same formulas as the app writes."""

    def __init__(self, table: Uid, data: TableData, layout: Layout) -> None:
        self.table = table
        self.data = data
        self.layout = layout
        self._titles = {column_title(data, index): index for index in reversed(range(data.columns))}
        self._uids = data.line_uids(1)
        self._summaries: dict[tuple[Uid, Path, int], Any] = {}
        self._shown: dict[tuple[int, Path, Path], _Shown | None] = {}
        # One set for each number of column fields, from all to none, each with all row fields.
        across = layout.columns
        self.sets = [
            _GroupSet(data, _FIRST_SET + gone, (*across[: len(across) - gone], *layout.rows))
            for gone in range(len(across) + 1)
        ]
        self.rows: _Axis
        self.columns: _Axis

    def column(self, item: PivotField | PivotValue) -> int:
        return self._titles[str(item.column)]

    def column_uid(self, item: PivotField | PivotValue) -> Any:
        return self._uids[self.column(item)]

    def group(self, down: Path, across: Path) -> tuple[_GroupSet, Path]:
        return self.sets[len(self.layout.columns) - len(across)], (*across, *down)

    def _without(self, down: Path, across: Path, field: str) -> tuple[_GroupSet, Path]:
        """Return the group of a cell with any value of one field."""
        columns, rows = self.layout.columns[: len(across)], self.layout.rows
        named = zip((*columns, *rows), (*across, *down), strict=False)
        path = tuple(name for item, name in named if item.column != field)
        if len(path) == len(across) + len(down):
            return self.group(down, across)
        fields = tuple(item for item in (*columns, *rows) if item.column != field)
        for known in self.sets:
            if known.fields[: len(path)] == fields[: len(path)]:
                return known, path
        made = _GroupSet(self.data, _FIRST_EXTRA_SET + len(self.sets), fields)
        self.sets.append(made)
        return made, path

    def summary(self, place: tuple[_GroupSet, Path], number: int) -> Any:
        groups, path = place
        known = groups.owner, path, number
        if known not in self._summaries:
            value = self.layout.values[number]
            column = self.column(value)
            cells = [self.data.value(row, column) for row in groups.groups[path].rows]
            self._summaries[known] = summarize(cells, value.summary)
        return self._summaries[known]

    def shown(self, row: _Line, column: _Line) -> _Shown | None:
        number = row.value or column.value
        known = number, row.names, column.names
        if known not in self._shown:
            self._shown[known] = self._calculate(row, column, number)
        return self._shown[known]

    def _calculate(self, row: _Line, column: _Line, number: int) -> _Shown | None:
        value, down, across = self.layout.values[number], row.names, column.names
        place = self.group(down, across)
        exists = place[1] in place[0].groups
        before = previous = None
        if value.show_as in RUNNING:
            field = str(value.running_in)
            above, left = self.rows.before(row, field), self.columns.before(column, field)
            if above or left:
                before = above or row, left or column
                previous = self.shown(*before)
        if not exists and previous is None:
            return None

        formula = _Formula(self, number)
        result: Any = None
        whole = self._whole(value, down, across)
        if exists and value.show_as == "index":
            result = formula.product(place, (self.sets[0], ()))
            result = _over(result, formula.product(self.group(down, ()), self.group((), across)))
            formula.step("DIVIDE")
        elif exists:
            result = formula.summary(place)
            if whole is not None:
                result = _over(result, formula.summary(whole))
                formula.step("DIVIDE")
            if value.show_as == "percent_running_total":
                low, high = decimal128.split(0)
                zero = {"number": 0.0, "decimal_low": low}
                formula.step("NUMBER", **zero, decimal_high=high)
                formula.call("IFERROR", 2)
                result = result or 0
        if previous is not None:
            assert before is not None
            formula.shown_cell(before[0].uid, before[1].uid)
            if exists:
                formula.step("ADD")
                result = None if result is None or previous.value is None else result + previous.value
            else:
                result = previous.value
        is_percent = value.show_as.startswith("percent")
        if is_percent:
            formula.record.flags.CopyFrom(new("FormulaFlags", **_PERCENT_FLAGS))
        return _Shown(result, formula, is_percent, before if previous is not None else None)

    def _whole(self, value: PivotValue, down: Path, across: Path) -> tuple[_GroupSet, Path] | None:
        """Return the group that a share is a part of."""
        match value.show_as:
            case "percent_of_total":
                return self.sets[0], ()
            case "percent_of_column":
                return self.group((), across)
            case "percent_of_row":
                return self.group(down, ())
            case "percent_of_parent_column":
                across = across[:-1]
                return self.group(down, across) if down or across else (self.sets[0], ())
            case "percent_of_parent_row":
                down = down[:-1]
                return self.group(down, across) if down or across else (self.sets[0], ())
            case "percent_running_total":
                return self._without(down, across, str(value.running_in))
        return None


def _over(value: Any, whole: Any) -> Any:
    return None if value is None or not whole else value / whole


# -- writing -------------------------------------------------------------------------------


class _Sheet:
    """The two grids of a pivot table: its own cells, and those with totals."""

    def __init__(self, grid: Grid, strings: DataList, formulas: DataList, formats: DataList) -> None:
        self.grid, self._strings, self._formulas, self._formats = grid, strings, formulas, formats
        self.reads: dict[tuple[int, int], tuple[int, Any]] = {}

    def label(self, row: int, column: int, value: Any, pattern: str | None = None) -> None:
        cell = self.grid.edit(row, column)
        if isinstance(value, dt.date):
            cell.kind, cell.seconds = codec.DATE, to_seconds(value)
            shape = new("NumberFormat", kind=261, date_pattern=pattern or "d. M. y")
            cell.date_format, cell.format_kind = self._formats.acquire(shape), codec.FORMAT_SLOTS["date_format"]
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            self._number(cell, value, new("NumberFormat", **PLAIN_NUMBER))
        else:
            text = _BLANK if value is None else str(value).upper() if isinstance(value, bool) else str(value)
            cell.kind, cell.string = codec.TEXT, self._strings.acquire(text)
            cell.text_format = self._formats.acquire(new("NumberFormat", kind=260))
            cell.format_kind = codec.FORMAT_SLOTS["text_format"]

    def calculated(self, row: int, column: int, shown: _Shown, shape: tuple[str, Any]) -> None:
        cell = self.grid.edit(row, column)
        cell.formula = self._formulas.acquire(shown.formula.record)
        slot, record = ("number_format", new("NumberFormat", **_PERCENT)) if shown.is_percent else shape
        self._number(cell, shown.value, record, slot)

    def _number(self, cell: CellData, value: Any, shape: Any, slot: str = "number_format") -> None:
        setattr(cell, slot, self._formats.acquire(shape))
        cell.format_kind = codec.FORMAT_SLOTS[slot]
        if value is not None:
            cell.kind = codec.CURRENCY if slot == "currency_format" else codec.NUMBER
            cell.decimal = decimal128.pack(value)


def build(pivot: TableData, source: TableData, layout: Layout) -> None:
    """Fill a pivot table from its source. Sizes and styles of the lines that stay are kept."""
    if source.is_locked or source.uid == pivot.uid:
        raise ValueError("the source of a pivot table is an ordinary table")
    titles = {column_title(source, index) for index in range(source.columns)}
    for item in (*layout.rows, *layout.columns, *layout.values):
        if item.column not in titles:
            raise ValueError(f"the source has no column {item.column!r} any more")
    _write(pivot, source, _lay_out(pivot.uid, _copy_source(pivot, source), layout))


def shown_value(pivot: TableData, layout: Layout, number: int, down: list[Check], across: list[Check]) -> Any:
    """Return what a pivot table shows for a value, as a share or running total too.

    ``down`` and ``across`` check the values of the groups, from the outside in.
    """
    cells = _lay_out(pivot.uid, source_copy(pivot), layout)

    def find(axis: _Axis, checks: list[Check]) -> _Line:
        shown = number if axis.values > 1 else 0
        for line in axis.lines:
            is_deep = line.value == shown and len(line.path) == len(checks)
            if is_deep and all(fits(group.value) for fits, group in zip(checks, line.path, strict=True)):
                return line
        raise LookupError("the pivot table has no such group")

    row, column = find(cells.rows, down), find(cells.columns, across)
    shown = cells.shown(row, column)
    return 0 if shown is None else shown.value


def _lay_out(table: Uid, data: TableData, layout: Layout) -> _Cells:
    """Group the copy of the source into the lines of the pivot table."""
    cells = _Cells(table, data, layout)
    on_rows = layout.has_values_on_rows

    def order(groups: list[Group], field: PivotField, names: Path) -> None:
        """Sort the groups of one level by name or by the total of a value."""
        if field.descending:
            groups.sort(key=_natural, reverse=True)
        if field.sort_by is not None:
            is_row = field in layout.rows
            for wanted in (True, False):  # groups without a total come last

                def total(group: Group, number: int = field.sort_by) -> Any:
                    path = (*names, group.name)
                    return cells.summary(cells.group(path, ()) if is_row else cells.group((), path), number)

                if wanted:
                    groups.sort(key=lambda g: total(g) or 0, reverse=field.descending)
                else:
                    groups.sort(key=lambda g: total(g) is None)

    amount = max(1, len(layout.values))
    cells.rows = _Axis(grouped_rows(data, layout.rows), layout.rows, amount if on_rows else 1, order)
    cells.columns = _Axis(grouped_rows(data, layout.columns), layout.columns, 1 if on_rows else amount, order)
    return cells


def _write(pivot: TableData, source: TableData, cells: _Cells) -> None:
    layout, store, on_rows = cells.layout, pivot.store, cells.layout.has_values_on_rows
    several = len(layout.values) > 1
    fields = {field: new_uuid() for field in (*layout.rows, *layout.columns)}
    name_row, name_column = make_uuid(_NAME_ROW), make_uuid(_NAME_COLUMN)
    has_name_row = bool(layout.rows) or not layout.columns or (several and not on_rows)
    has_name_column = on_rows or (bool(layout.columns) and not layout.rows)
    top = [fields[f] for f in layout.columns] + [name_row] * has_name_row
    left = [fields[f] for f in layout.rows] + [name_column] * has_name_column
    rows, columns = cells.rows.lines, cells.columns.lines

    # The table itself has no totals; the view has all lines.
    own_rows = [*top, *(line.uid for line in rows if not line.is_total)]
    own_columns = [*left, *(line.uid for line in columns if not line.is_total)]
    view_rows, view_columns = [*top, *(line.uid for line in rows)], [*left, *(line.uid for line in columns)]
    _resize(pivot, own_rows, own_columns, len(top), len(left))
    at_row = {key(uid): index for index, uid in enumerate(own_rows)}
    at_column = {key(uid): index for index, uid in enumerate(own_columns)}

    info = store.edit(pivot.info)
    summary = store.edit(info.group_rows)
    content = summary.data
    for name in ("texts", "formulas", "number_formats"):
        store.edit(getattr(content, name)).ClearField("entries")
    extra_grid = Grid(store, content)
    for place in list(extra_grid):
        extra_grid.put(*place, None)
    own = _Sheet(pivot.grid, pivot.list("string"), pivot.list("formula"), pivot.list("format"))
    extra = _Sheet(
        extra_grid,
        DataList(store, content.texts.id, "text"),
        DataList(store, content.formulas.id, "formula"),
        DataList(store, content.number_formats.id, "format"),
    )

    def put(row: int, column: int, value: Any, pattern: str | None = None) -> None:
        """Write a label to the table, or to the totals if its line is one of those."""
        places = at_row.get(key(view_rows[row])), at_column.get(key(view_columns[column]))
        if None in places:
            extra.label(row, column, value, pattern)
        else:
            own.label(*places, value, pattern)  # type: ignore[arg-type]

    _write_labels(cells, on_rows, len(top), len(left), has_name_row, put)

    shapes = [_shape(source, cells.column(value), value) for value in layout.values]
    calculated: list[tuple[bool, tuple[int, int], tuple[int, int], _Shown]] = []
    places: dict[tuple[tuple[int, int], tuple[int, int]], tuple[tuple[int, int] | None, tuple[int, int]]] = {}
    for row, down in enumerate(rows, len(top)):
        for column, across in enumerate(columns, len(left)):
            here = at_row.get(key(down.uid)), at_column.get(key(across.uid))
            is_own = None not in here
            places[key(down.uid), key(across.uid)] = (here if is_own else None), (row, column)  # type: ignore[assignment]
            shown = cells.shown(down, across) if layout.values else None
            if shown is not None:
                at = here if is_own else (row, column)
                (own if is_own else extra).calculated(*at, shown, shapes[down.value or across.value])  # type: ignore[arg-type,misc]
                calculated.append((is_own, at, (row, column), shown))  # type: ignore[arg-type]

    _count_lines(store, content, extra_grid, len(view_rows), len(view_columns))
    extra_grid.flush(content)
    for entries in (extra._strings, extra._formulas, extra._formats):
        entries.flush()
    _write_maps(pivot, info, summary, view_rows, view_columns, cells)
    _write_owner(pivot, source, cells, fields, on_rows)
    summed = _write_groups(cells, fields, store[pivot.model.pivot].values.summaries)
    _write_graph(pivot, source, cells, calculated, places, summed)
    _hide_totals(pivot, cells, len(top), len(left))


def _write_labels(
    cells: _Cells, on_rows: bool, top: int, left: int, has_name_row: bool, put: Callable[..., None]
) -> None:
    """Write the names of fields, values and groups into the ``top`` header rows and ``left`` header columns."""
    layout, rows, columns = cells.layout, cells.rows.lines, cells.columns.lines
    for index, field in enumerate(layout.columns):
        put(index, left - 1, _field_name(field))
    if has_name_row:
        for index, field in enumerate(layout.rows):
            put(top - 1, index, _field_name(field))
        if on_rows:
            put(top - 1, left - 1, "Values")
    names = [f"{value.column} ({SUMMARY_TITLES[value.summary]})" for value in layout.values]
    if on_rows:
        for row, line in enumerate(rows, top):
            put(row, left - 1, names[line.value])
    elif len(layout.values) > 1:
        for column, line in enumerate(columns, left):
            put(top - 1, column, names[line.value])
    elif names:
        put(*((top - 1, left) if has_name_row else (top, 0)), names[0])
    for index, field, label in _group_labels(cells.rows):
        put(top + index, field, *label)
    for index, field, label in _group_labels(cells.columns):
        put(field, left + index, *label)


def _field_name(field: PivotField) -> str:
    part = GROUPING_TITLES.get(field.by)
    return f"{field.column} ({part})" if part else str(field.column)


def _group_labels(axis: _Axis) -> Iterator[tuple[int, int, tuple[Any, str]]]:
    """Yield (line, level, label): each group is named on its first line and on its total, or on all lines."""
    shown: Path = ()
    for index, line in enumerate(axis.lines):
        if line.value:
            continue
        if line.is_total:
            level = len(line.path) - 1
            if level < 0:
                yield index, 0, (_GRAND_TOTAL, "")
            else:
                yield index, level, (line.path[level].value, date_pattern(line.path[level].by))
            shown = ()
            continue
        for level, group in enumerate(line.path):
            if line.names[: level + 1] != shown[: level + 1] or axis.fields[level].repeat_labels:
                yield index, level, (group.value, date_pattern(group.by))
        shown = line.names


def _shape(source: TableData, column: int, value: PivotValue) -> tuple[str, Any]:
    """Return the format for the results: that of the source, except for counts."""
    if not value.summary.startswith("count"):
        for row in range(source.model.header_row_count, source.rows):
            cell = source.grid.read(row, column)
            for slot in ("number_format", "currency_format"):
                if cell is not None and cell.format_kind == codec.FORMAT_SLOTS[slot]:
                    return slot, source.list("format")[getattr(cell, slot)]
            if cell is not None and cell.kind != codec.EMPTY:
                break
    return "number_format", new("NumberFormat", **PLAIN_NUMBER)


def _resize(pivot: TableData, rows: list[Any], columns: list[Any], header_rows: int, header_columns: int) -> None:
    """Empty the table and give it new lines. Lines with a known identifier keep size and style."""
    pivot.is_locked = False
    for row, column in list(pivot.grid):
        cell = pivot.grid.edit(row, column)
        styles = cell.cell_style, cell.text_style
        cell.cell_style = cell.text_style = None
        pivot.clear(row, column)
        if styles != (None, None):
            cell = pivot.grid.edit(row, column)
            cell.cell_style, cell.text_style = styles
    for axis, uids in enumerate((rows, columns)):
        old = {key(uid): index for index, uid in enumerate(pivot.line_uids(axis))}
        pivot.restructure(axis, _origins(old, uids, (header_rows, header_columns)[axis]))
        pivot.set_line_uids(axis, uids)
    model = pivot.edit_model()
    model.header_row_count, model.header_column_count = header_rows, header_columns
    model.footer_row_count = 0
    pivot.is_locked = True


def _origins(old: dict[Uid, int], uids: list[Any], headers: int) -> list[int | None]:
    """Return the present index of each new line. Headers, and all lines of a copy, are known by their place."""
    found = [old.get(key(uid)) for uid in uids]
    is_copy = len(old) == len(uids) and all(at is None for at in found[headers:])
    free = set(range(len(old))) - set(found)
    return [i if at is None and i in free and (i < headers or is_copy) else at for i, at in enumerate(found)]


def _count_lines(store: Any, content: Any, grid: Grid, rows: int, columns: int) -> None:
    by_row = {row: len(found) for row, found in grid.rows.items()}
    by_column: dict[int, int] = {}
    for _, column in grid:
        by_column[column] = by_column.get(column, 0) + 1
    for bucket, size, counts in (
        (content.row_sizes.sizes, rows, by_row),
        (content.column_sizes, columns, by_column),
    ):
        headers = store.edit(bucket).lines
        del headers[:]
        for index in range(size):
            headers.add(index=index, size=0.0, hidden=0, cell_count=counts.get(index, 0))


def _write_maps(
    pivot: TableData, info: Any, summary: Any, view_rows: list[Any], view_columns: list[Any], cells: _Cells
) -> None:
    store = pivot.store
    near = info.group_rows.id
    if info.shown_lines.id not in store:
        info.shown_lines.CopyFrom(store.add(new("LineUuids"), near=near))
    if info.pivot_lines.id not in store:
        uids = store.add(new("LineUuids"), near=near)
        info.pivot_lines.CopyFrom(store.add(new("PivotLines", lines=uids), near=near))
    for target in (info.shown_lines, summary.lines):
        write_uids(store.edit(target), 0, view_rows)
        write_uids(store.edit(target), 1, view_columns)
    order = store.edit(store[info.pivot_lines].lines)
    write_uids(order, 0, cells.rows.group_uids)
    write_uids(order, 1, cells.columns.group_uids)
    for axis in (0, 1):
        write_uids(store.edit(store[info.row_order].lines), axis, [])
    vendor = store.edit(summary.formats)
    del vendor.cells[:]


def _write_owner(
    pivot: TableData, source: TableData, cells: _Cells, fields: dict[PivotField, Any], on_rows: bool
) -> None:
    """Store the settings."""
    store, layout, model = pivot.store, cells.layout, pivot.edit_model()
    if model.pivot.id not in store:
        options = store.add(new("PivotLineOptions"), near=pivot.identifier)
        made = new("Pivot", line_options=options)
        model.pivot.CopyFrom(store.add(made, near=pivot.identifier))
    owner = store.edit(model.pivot)
    kept = owner.line_options.id
    owner.Clear()
    lower, upper = owner_uid(pivot.uid, _SOURCE_KIND)
    owner.uuid.low, owner.uuid.high = lower, upper
    for target, listed in (
        (owner.rows, layout.rows),
        (owner.columns, layout.columns),
    ):
        target.SetInParent()
        target.columns.extend(_group_column(cells, field, fields) for field in listed)
    owner.values.SetInParent()
    grouped = [*layout.rows, *layout.columns]
    for value in layout.values:
        aggregate = owner.values.summaries.add(
            column_uuid=cells.column_uid(value),
            level=0,
            function=SUMMARIES[value.summary],
            show_as=SHOW_AS.index(value.show_as),
            uuid=new_uuid(),
        )
        running = next((f for f in grouped if f.column == value.running_in), grouped[0] if grouped else None)
        if running is not None:
            aggregate.running_column_uuid.CopyFrom(cells.column_uid(running))
    owner.values_on_columns = 0 if on_rows else 1
    owner.field_7 = 0
    owner.source_table_uuid.low, owner.source_table_uuid.high = source.uid
    owner.refreshed = to_seconds(dt.datetime.now())
    owner.line_options.id = kept
    owner.hide_total_row, owner.hide_total_column = not layout.total_rows, not layout.total_columns
    owner.source_table_name = source.model.name
    header_rows = source.model.header_row_count
    watched = (
        Area(0, 0, 0, 0),
        Area(header_rows, 0, cells.data.rows - 1, source.columns - 1),
        Area(0, 0, max(header_rows, 1) - 1, source.columns - 1),
    )
    owner.source_ranges.next_key = 0
    for index, area in enumerate(watched):
        owner.source_ranges.formulas.add(key=index, formula=area_formula(area, source.uid))
    for name in ("field_18", "field_19", "field_20"):
        getattr(owner, name).CopyFrom(new_uuid())

    options = store.edit(kept)
    options.Clear()
    rules = [aggregate.uuid for aggregate in owner.values.summaries]
    for field, uid in fields.items():
        by_value = field.sort_by is not None
        flags = NO_TOTALS * (not field.totals) + REPEAT_LABELS * field.repeat_labels
        flags += BY_VALUE * by_value + DESCENDING * field.descending
        if flags:
            options.item_uuids.add().CopyFrom(uid)
            options.options.append(flags)
            rule = rules[field.sort_by] if field.sort_by is not None else make_uuid({"low": 0, "high": 0})
            options.sort_value_uuids.add().CopyFrom(rule)


def _group_column(cells: _Cells, field: PivotField, fields: dict[PivotField, Any]) -> Any:
    return new(
        "CategoryColumn",
        column_uuid=cells.column_uid(field),
        kind=GROUPINGS.index(field.by),
        uuid=fields[field],
    )


def _write_groups(cells: _Cells, fields: dict[PivotField, Any], aggregates: Any) -> dict[int, int]:
    """Store every way the source is grouped. Return source column → number of its summary cells."""
    data, store = cells.data, cells.data.store
    owner = store.edit(data.model.groupings)
    old = [reference.id for reference in owner.groupings]
    del owner.groupings[:]
    store.drop(*old)
    for groups in cells.sets:
        record = new("Grouping", enabled=True, next_cell_column=groups.kind, group={"uuid": ROOT})
        record.uuid.CopyFrom(_uuid_of(groups.owner))
        record.columns.extend(_group_column(cells, field, fields) for field in groups.fields)
        record.summaries.extend(aggregates or [new("Summary", **_NO_SUMMARY)])
        reference = store.add(record, near=data.identifier)
        owner.groupings.add().CopyFrom(reference)
        store_groups(data, store.edit(reference), groups.root, groups.kind, is_pivot=True)
    columns = dict.fromkeys(cells.column(value) for value in cells.layout.values)
    return {column: number for number, column in enumerate(columns)}


def _write_graph(
    pivot: TableData,
    source: TableData,
    cells: _Cells,
    calculated: list[Any],
    places: dict[Any, Any],
    summed: dict[int, int],
) -> None:
    table, engine = pivot.uid, pivot.context.engine
    ghosts, totals = owner_uid(table, WATCHER_KIND), owner_uid(table, _SUMMARY_KIND)
    own: list[Any] = []
    extra: list[Any] = []
    for is_own, at, _, shown in calculated:
        reads: dict[Precedent, None] = {}
        for groups, path in shown.formula.places:
            number = summed[cells.column(cells.layout.values[shown.formula._number])]
            if is_own:
                reads[graph_cell(groups.owner, 1)] = None
            reads[graph_cell(groups.owner, groups.groups[path].cells[number])] = None
        if shown.before is not None:
            here, there = places[key(shown.before[0].uid), key(shown.before[1].uid)]
            if here is not None:
                reads[Precedent(table, here[0], here[1], here[0], here[1])] = None
            reads[Precedent(totals, there[0], there[1], there[0], there[1])] = None
            reads |= dict.fromkeys(graph_cell(ghosts, ghost) for ghost in (11, 18, 20))
        (own if is_own else extra).append((*at, list(reads)))
    owners = [groups.owner for groups in cells.sets]
    model = pivot.model
    engine.write(
        table,
        own,
        size=(pivot.rows, pivot.columns),
        headers=(model.header_row_count, model.header_column_count),
        groups=[*owners, table],
    )
    engine.write(table, extra, kind=_SUMMARY_KIND, groups=[*owners, table])
    watch = [Precedent(source.uid, 0, 0, 0, 0)], [], [], [graph_cell(ghosts, 16)]
    engine.write(table, ((0, column, reads) for column, reads in enumerate(watch)), kind=_SOURCE_KIND)
    pivot.formulas_changed, pivot.values_changed = False, True


def _hide_totals(pivot: TableData, cells: _Cells, top: int, left: int) -> None:
    """Hide the totals that the settings switch off."""
    layout = cells.layout
    states = pivot.edit_model().hidden_lines.lines
    for axis, first, extent, shown in (
        (cells.rows, top, states.rows, layout.total_rows),
        (cells.columns, left, states.columns, layout.total_columns),
    ):
        extent.ClearField("hidden_total_lines")
        del extent.hidden_totals[:]
        for index, line in enumerate(axis.lines, first):
            if line.is_total and not (axis.fields[len(line.path) - 1].totals if line.path else shown):
                extent.hidden_total_lines.ranges.add(first=index)
                extent.hidden_totals.add(group_uuid=line.uid, hidden=True)
