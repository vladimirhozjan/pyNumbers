"""Categories: rows in groups by the values of a column, with a summary for each group."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any, NamedTuple

from ..coordinates import column_name
from ..core import decimal128
from ..core.schema import new
from ..core.store import new_uuid
from ..display import show, show_date
from ..engine import owner_uid
from ..formula.names import Uid
from ..formula.references import Precedent
from .cellcodec import NUMBER, CellData
from .datalist import DataList
from .grid import Grid
from .grouping import (
    ALL_ROWS,
    CATEGORY_COLUMN,
    GROUPINGS,
    PLAIN_NUMBER,
    ROOT,
    SUMMARIES,
    Group,
    GroupedBy,
    Read,
    Summary,
    column_positions,
    date_pattern,
    graph_cell,
    key,
    make_uuid,
    name_groups,
    split,
    store_groups,
    summarize,
    summary_formula,
    summary_name,
    write_uids,
)

if TYPE_CHECKING:
    from .data import TableData
    from .table import Table

_GROUP_KIND, _SUMMARY_KIND = 8, 9
_AS_SHOWN = 11  # A formula takes the summary that the group row shows.


class CategoryLevel(NamedTuple):
    """One level of categories: a column and how its values form groups."""

    column: str
    by: GroupedBy


class Categories:
    """The categories of a table: ``table.categories``.

    >>> table.categories.group_by("Region", ("Date", "month"), summaries={"Price": "sum"})
    >>> for group in table.categories.groups:
    ...     print(group.value, group.rows)
    """

    __slots__ = ("_data", "_table")

    def __init__(self, table: Table) -> None:
        self._table = table
        self._data: TableData = table._data

    @property
    def _record(self) -> Any:
        return grouping_of(self._data)

    @property
    def levels(self) -> list[CategoryLevel]:
        """What the rows are grouped by, from the outside in; empty without categories."""
        record = self._record
        if record is None or not record.enabled:
            return []
        positions = column_positions(self._data)
        return [
            CategoryLevel(column_name(positions[key(g.column_uuid)]), GROUPINGS[g.kind])
            for g in record.columns
            if key(g.column_uuid) in positions
        ]

    @property
    def summaries(self) -> dict[str, str]:
        """Summary of each column in the group rows, by column letter: ``{"C": "sum"}``."""
        record = self._record
        if record is None or not record.enabled:
            return {}
        positions = column_positions(self._data)
        return {
            column_name(positions[key(a.column_uuid)]): summary_name(a.function)
            for a in record.summaries
            if a.level == 1 and key(a.column_uuid) in positions
        }

    @property
    def groups(self) -> list[Group]:
        """The groups with their row numbers (from 0), worked out from the present values."""
        record = self._record
        if record is None or not record.enabled:
            return []
        root = group_rows(self._data)
        folded = {key(uid) for uid in self._folded}
        summaries = self.summaries
        columns = {letter: self._table._column(letter) for letter in summaries}
        for group in root.walk():
            group.collapsed = group is not root and key(group.uid) in folded
            for letter, summary in summaries.items():
                values = [self._data.value(row, columns[letter]) for row in group.rows]
                group.summaries[letter] = summarize(values, summary)
        return root.groups

    def group_by(
        self,
        *columns: str | int | tuple[str | int, GroupedBy],
        summaries: Mapping[str | int, Summary] | None = None,
    ) -> None:
        """Group the rows by one to five columns; dates also by a part of them.

        >>> table.categories.group_by("Region", ("Date", "month"), summaries={"Price": "sum"})

        Own borders are not supported in a table with categories: those that it has are removed.
        """
        if not 1 <= len(columns) <= 5:
            raise ValueError("categories need one to five columns")
        uids = self._data.line_uids(1)
        record = grouping_of(self._data, edit=True)
        old = {key(g.column_uuid): g.uuid for g in record.columns}
        levels = []
        for item in columns:
            name, by = item if isinstance(item, tuple) else (item, "value")
            uid = uids[self._table._column(name)]
            if by not in GROUPINGS:
                raise ValueError(f"group by one of {', '.join(GROUPINGS)}")
            known = old.get(key(uid)) or new_uuid()
            levels.append(
                new(
                    "CategoryColumn",
                    column_uuid=uid,
                    kind=GROUPINGS.index(by),
                    uuid=known,
                )
            )
        del record.columns[:]
        record.columns.extend(levels)
        del record.summaries[:]
        for name, summary in (summaries or {}).items():
            if summary not in SUMMARIES:
                raise ValueError(f"a summary is one of {', '.join(SUMMARIES)}")
            for level in range(1, len(levels) + 1):
                record.summaries.add(
                    column_uuid=uids[self._table._column(name)],
                    level=level,
                    function=SUMMARIES[summary],
                    show_as=0,
                )
        record.enabled = True
        self._data.drop_borders()
        self._data.changed = self._data.values_changed = True

    def collapse(self, *path: Any) -> None:
        """Fold a group to its own row: ``collapse("North")``, or ``collapse("North", "Paper")`` one level deeper.

        Name a group by its value or by the title that the app shows, such as ``"January 2026"``.
        """
        self._fold([*self._folded, self._uid_at(path)])

    def expand(self, *path: Any) -> None:
        """Unfold a group, or all of them when no group is given."""
        gone = key(self._uid_at(path)) if path else None
        self._fold([uid for uid in self._folded if gone is not None and key(uid) != gone])

    @property
    def _folded(self) -> list[Any]:
        states = self._data.model.hidden_lines.lines
        return list(states.rows.collapsed_groups)

    def _fold(self, uids: list[Any]) -> None:
        extent = self._data.edit_model().hidden_lines.lines.rows
        kept = {key(uid): new("Uuid", low=uid.low, high=uid.high) for uid in uids}
        del extent.collapsed_groups[:]
        extent.collapsed_groups.extend(kept.values())
        self._data.changed = True

    def _uid_at(self, path: tuple[Any, ...]) -> Any:
        groups, found = self.groups, None
        for value in path:
            if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
                value = dt.datetime(value.year, value.month, value.day)
            found = next((group for group in groups if group.value == value), None)
            if found is None:
                titles = {_plain(group_title(self._data, group)): group for group in groups}
                found = titles.get(_plain(str(value)))
            if found is None:
                names = ", ".join(repr(group_title(self._data, group)) for group in groups)
                raise KeyError(f"no group {value!r} among {names}")
            groups = found.groups
        if found is None:
            raise ValueError("say which group to fold")
        return found.uid

    def remove(self) -> None:
        """Show the rows without groups again."""
        record = grouping_of(self._data, edit=True)
        self._data.__dict__.pop("borders", None)
        record.enabled = False
        del record.columns[:], record.summaries[:], record.totals[:]
        root = {"uuid": ROOT, "label": {}}
        record.group.CopyFrom(new("CategoryGroup", **root))
        self._data.store.edit(self._data.info).ClearField("shown_lines")
        self._data.changed = self._data.values_changed = True

    def __bool__(self) -> bool:
        return bool(self.levels)

    def __repr__(self) -> str:
        return f"<Categories by {', '.join(level.column for level in self.levels) or 'nothing'}>"


def grouping_of(data: TableData, *, edit: bool = False) -> Any:
    """Return the ``Grouping`` of a table."""
    owner = data.model.groupings.id
    if owner not in data.store or not data.store[owner].groupings:
        return None
    reference = data.store[owner].groupings[0]
    return data.store.edit(reference) if edit else data.store[reference]


def is_grouped(data: TableData) -> bool:
    record = grouping_of(data)
    return record is not None and record.enabled and bool(record.columns)


# -- grouping ----------------------------------------------------------------------------


def group_rows(data: TableData, read: Read | None = None) -> Group:
    """Return the groups of a table in categories. ``read`` gives values that are not in the cells yet."""
    positions, model, record = column_positions(data), data.model, grouping_of(data)
    levels = [
        (positions[key(g.column_uuid)], GROUPINGS[g.kind]) for g in record.columns if key(g.column_uuid) in positions
    ]
    rows = range(model.header_row_count, data.rows - model.footer_row_count)
    root = Group(None, list(rows))
    split(read or data.value, root, levels)
    name_groups(root, data.context.group_ids)
    return root


# -- formulas that refer to groups -----------------------------------------------------------


def group_owner(data: TableData) -> Uid:
    """Return the identifier by which formulas know the groups of a table."""
    return owner_uid(data.uid, _GROUP_KIND)


def summary_codes(data: TableData) -> dict[Uid, int]:
    """Return the summary that each column shows, by the identifier of the column."""
    return {key(a.column_uuid): a.function for a in grouping_of(data).summaries if a.level == 1}


def make_reference(data: TableData, column: int, group: Group) -> Any:
    """Return what a formula stores to refer to the summary of a column in a group."""
    summary = new("Summary", column_uuid=data.line_uids(1)[column], function=_AS_SHOWN)
    formula = summary_formula(grouping_of(data).uuid, summary, group.uid, group.level)
    return formula.tokens.tokens[0].group_value.address


def column_title(data: TableData, column: int) -> str:
    """Return the name by which formulas know a column: its header, or else its letter."""
    rows = data.model.header_row_count
    text = data.value(rows - 1, column) if rows else None
    return column_name(column) if text is None else str(text)


def group_title(data: TableData, group: Group) -> str:
    """Return the text of the group row."""
    match group.value:
        case None:
            return "(blank)"
        case bool() as chosen:
            by = grouping_of(data).columns[group.level - 1].column_uuid
            header = column_title(data, column_positions(data)[key(by)])
            return f"{'Is' if chosen else 'Not'} “{header}”\N{LEFT-TO-RIGHT MARK}"
        case dt.date() as day:
            return show_date(day, date_pattern(group.by))
        case value:
            return show(value)


def _plain(title: str) -> str:
    return title.replace("\N{LEFT-TO-RIGHT MARK}", "").casefold()


def path_to(data: TableData, uid: Any) -> list[Group] | None:
    """Return the groups from the outside in to the one with an identifier."""

    def search(groups: list[Group]) -> list[Group] | None:
        for group in groups:
            below = [] if key(group.uid) == key(uid) else search(group.groups)
            if below is not None:
                return [group, *below]
        return None

    return search(group_rows(data).groups)


def group_at(data: TableData, path: list[str]) -> Group | None:
    """Return the group with these titles, from the outside in."""
    groups, found = group_rows(data).groups, None
    for title in path:
        found = next((group for group in groups if _plain(group_title(data, group)) == _plain(title)), None)
        if found is None:
            return None
        groups = found.groups
    return found


def group_cells(data: TableData, reference: Any) -> list[Precedent]:
    """Return the cells of the graph that a reference to a group follows, as stored last."""
    own, record = group_owner(data), grouping_of(data)
    cells = [graph_cell(own, 0), graph_cell(own, 1)]
    summed = list(summary_codes(data))
    if key(reference.column_uuid) in summed:
        number, nodes = summed.index(key(reference.column_uuid)), [record.group]
        while nodes:
            node = nodes.pop()
            if key(node.uuid) == key(target_group(reference)) and number < len(node.cells):
                cells.append(graph_cell(own, node.cells[number].column))
            nodes += [*node.children, *(data.store[child] for child in node.child_records)]
    return cells


def target_group(reference: Any) -> Any:
    """Return the identifier of the group that a reference names."""
    return reference.group_uuid


# -- writing -----------------------------------------------------------------------------


def write_groups(data: TableData) -> None:
    """Store the groups as the app would have calculated them, and their graph."""
    store, info = data.store, data.store.edit(data.info)
    record = grouping_of(data, edit=True)
    root = group_rows(data)
    groups = [group for group in root.walk() if group is not root]
    store_groups(data, record, root, _GROUP_KIND)

    row_uids, column_uids = data.line_uids(0), data.line_uids(1)
    group_rows_record = store.edit(info.group_rows)
    header_rows = data.model.header_row_count
    footers = row_uids[len(row_uids) - data.model.footer_row_count :]
    body = list(_in_view(root, row_uids))
    top, all_columns = row_uids[:header_rows], [make_uuid(CATEGORY_COLUMN), *column_uids]
    if info.shown_lines.id not in store:
        made = store.add(new("LineUuids"), near=info.group_rows.id)
        info.shown_lines.CopyFrom(made)
    view = store.edit(info.shown_lines)
    write_uids(view, 0, [*top, make_uuid(ALL_ROWS), *body, *footers])
    write_uids(view, 1, all_columns)
    write_uids(store.edit(store[info.row_order].lines), 0, [*top, *body, *footers])
    lines = store.edit(group_rows_record.lines)
    write_uids(lines, 0, [group.uid for group in groups])
    write_uids(lines, 1, all_columns)
    _write_summary_cells(data, group_rows_record, record, groups)
    _write_vendor(store, group_rows_record, record)

    own = owner_uid(data.uid, _GROUP_KIND)
    summed = {key(a.column_uuid): None for a in record.summaries}
    positions = column_positions(data)
    columns = sorted((positions[uid], number) for number, uid in enumerate(summed))
    cells = [
        (index, column + 1, [graph_cell(own, group.cells[number])])
        for index, group in enumerate(groups)
        for column, number in columns
    ]
    data.context.engine.write(data.uid, cells, kind=_SUMMARY_KIND, groups=[own])


def _in_view(group: Group, row_uids: list[Any]) -> Iterator[Any]:
    for item in group.groups:
        yield item.uid
        if item.groups:
            yield from _in_view(item, row_uids)
        else:
            yield from (row_uids[row] for row in item.rows)


def _write_summary_cells(data: TableData, group_rows_record: Any, record: Any, groups: list[Group]) -> None:
    """Fill the cells of the group rows, with formulas that the app calculates."""
    store, content = data.store, group_rows_record.data
    positions = column_positions(data)
    summaries = sorted((positions[key(a.column_uuid)] + 1, a.level, a) for a in record.summaries)
    grid = Grid(store, content)
    formulas = DataList(store, content.formulas.id, "formula")
    formats = DataList(store, content.number_formats.id, "format")
    for row, column in list(grid):
        cell = grid.read(row, column)
        if cell is not None:
            formulas.release(cell.formula)
            formats.release(cell.number_format)
        grid.put(row, column, None)
    columns: dict[int, int] = {}
    rows: dict[int, int] = {}
    for row, group in enumerate(groups):
        for column, level, summary in summaries:
            if level == group.level:
                values = [data.value(line, column - 1) for line in group.rows]
                cell = _summary_cell(summarize(values, summary_name(summary.function)), formats)
                cell.formula = formulas.acquire(summary_formula(record.uuid, summary, group.uid, summary.level))
                grid.put(row, column, cell)
                columns[column] = columns.get(column, 0) + 1
                rows[row] = rows.get(row, 0) + 1
    grid.flush(content)
    formulas.flush()
    formats.flush()
    for bucket, count, cells in (
        (content.row_sizes.sizes, range(len(groups)), rows),
        (content.column_sizes, sorted(columns), columns),
    ):
        headers = store.edit(bucket).lines
        del headers[:]
        for index in count:
            headers.add(index=index, size=0.0, hidden=0, cell_count=cells.get(index, 0))


def _summary_cell(value: Any, formats: DataList) -> CellData:
    cell = CellData()
    if value is not None:
        cell.kind, cell.decimal = NUMBER, decimal128.pack(value)
        cell.number_format, cell.format_kind = formats.acquire(new("NumberFormat", **PLAIN_NUMBER)), 1
    return cell


def _write_vendor(store: Any, group_rows_record: Any, record: Any) -> None:
    """Tell the app which summary a new group gets."""
    vendor = store.edit(group_rows_record.formats)
    kept = [entry for entry in vendor.cells if (entry.line.level, entry.line.part) == tuple(ALL_ROWS.values())]
    del vendor.cells[:]
    for summary in record.summaries:
        level = {"level": summary.level, "part": 1}
        entry = vendor.cells.add(line=level, column_uuid=summary.column_uuid)
        entry.format.field_2 = 0
        entry.format.format_flags = entry.format.field_29 = 0
        entry.format.formula.field_1 = 3
        entry.format.formula.formula.CopyFrom(summary_formula(record.uuid, summary, make_uuid(ROOT), summary.level))
    vendor.cells.extend(kept)
