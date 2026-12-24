"""The calculation graph that Numbers keeps next to the formulas.

Numbers calculates formulas itself, but only those that the graph lists. For each
table with changed formulas pynumbers writes the graph again: one record per formula,
with the cells it reads. All tables are then marked "to calculate", so the app brings
every value up to date when it opens the document.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from .core.schema import new
from .core.store import ObjectStore
from .formula.names import Uid
from .formula.parser import cf_uuid
from .formula.references import (
    PLACE_FUNCTIONS,
    VOLATILE_RANDOM,
    VOLATILE_TIME,
    Precedent,
    functions_used,
    group_references,
    precedents,
    spill_owner,
)

TABLE_KIND, CHART_KIND, WATCHER_KIND = 1, 2, 35
# Everything in a table that can own formulas: cells, highlighting, filters, merges, sort, categories …
OWNER_KINDS = (TABLE_KIND, 3, 4, 5, 6, 8, 9, 10, 11, 12, 35)
# A pivot table also owns a copy of its source, with groups. All its owners are this close together.
PIVOT_SOURCE_KIND = 100
OWNER_SPAN = 512
FindGroup = Callable[[Any], list[Precedent]]
_NOWHERE = {
    "first_column": 0x7FFF,
    "first_row": 0x7FFFFFFF,
    "last_column": 0x7FFF,
    "last_row": 0x7FFFFFFF,
}
# Cells of this owner stand for things that are not cells: the clock, the dice.
_CLOCK, _DICE, _GEOMETRY = (0, 1), (0, 3), (0, 4)
# The app looks for the record of a cell only in the tile that covers it.
_TILE_ROWS, _TILE_COLUMNS = 128, 32


def owner_uid(table: Uid, kind: int) -> Uid:
    """Return the UUID of one of a table's formula owners."""
    return (table[0] + (0 if kind in (TABLE_KIND, CHART_KIND) else kind)) & 0xFFFFFFFFFFFFFFFF, table[1]


_FLAVORS = {2: "the formula refers to cells that are gone", 3: "the formula refers to itself"}
_REASONS = {
    4: "the formula refers to cells that are gone",
    5: "division by zero",
    7: "the formula refers to itself",
    8: "a value has the wrong type",
    11: "an argument is not allowed",
    13: "a cell that the formula refers to has an error",
    14: "an argument is out of bounds",
    24: "an argument is out of bounds",
    26: "the value was not found",
    40: "an argument is out of bounds",
    54: "an argument is out of bounds",
    58: "an argument is out of bounds",
    61: "no number was found that solves this",
    62: "an argument is not a number",
    69: "there are not enough values",
    70: "an argument is out of bounds",
    71: "an argument has the wrong unit",
    72: "an argument has the wrong unit",
    73: "amounts in two currencies cannot be used together",
    78: "the result is empty",
    93: "the character is not allowed",
    138: "other cells are in the way of the result",
    140: "the result does not fit into the table",
}
"""Error numbers of the app in words. The meaning was found by trying formulas."""


_GRAPH_FIELDS = (
    "formulas",
    "areas",
    "special_cells",
    "whole_columns",
    "whole_rows",
    "cell_records",
    "area_records",
    "errors",
    "uuid_uses",
    "spilled_results",
)


class CalculationEngine:
    def __init__(self, store: ObjectStore) -> None:
        self._store = store
        self.identifier = store.find("Calculation")[0]
        self._owners: dict[Uid, tuple[int, int]] = {}  # UUID → (short number, dependencies object)
        tracker = store[self.identifier].dependencies
        for reference in tracker.formula_holders:
            holder = store[reference]
            uid = holder.uuid.low, holder.uuid.high
            self._owners[uid] = holder.number, reference.id
        numbers = [e.number for e in tracker.holder_uuids.holders]
        self._next_number = max([*numbers, *(n for n, _ in self._owners.values())], default=7) + 1

    def number(self, uid: Uid) -> int | None:
        owner = self._owners.get(uid)
        return owner[0] if owner else None

    def add_table(self, table: Uid, info: int) -> None:
        """Register a new table with all its formula owners."""
        for kind in OWNER_KINDS:
            self._add_owner(table, kind, info if kind == TABLE_KIND else None)

    def add_pivot_source(self, copy: Uid, pivot: Uid) -> None:
        """Register the copy of the source that belongs to a pivot table."""
        self._add_owner(copy, TABLE_KIND, None)
        holder = self._store.edit(self._owners[copy][1])
        holder.kind = PIVOT_SOURCE_KIND
        holder.main_uuid.low, holder.main_uuid.high = pivot
        for kind in OWNER_KINDS[1:]:
            self._add_owner(copy, kind, None)

    def _add_owner(self, table: Uid, kind: int, info: int | None) -> None:
        uid = owner_uid(table, kind)
        if uid in self._owners:
            return
        number = self._next_number
        self._next_number += 1
        holder = new(
            "FormulaHolder",
            uuid={"low": uid[0], "high": uid[1]},
            number=number,
            kind=kind,
        )
        for name in ("whole_columns", "whole_rows"):
            spans = getattr(holder, name)
            spans.table_area.CopyFrom(new("CellRectangle", **_NOWHERE))
            spans.body_area.CopyFrom(spans.table_area)
        holder.name_lookups.cells.SetInParent()
        if info is not None:
            holder.object.id = info
        else:
            holder.main_uuid.low, holder.main_uuid.high = table
        self._store.edit(self.identifier)
        reference = self._store.add(holder, near=self.identifier)
        tracker = self._store.edit(self.identifier).dependencies
        tracker.formula_holders.add().CopyFrom(reference)
        tracker.holder_uuids.holders.add(number=number, uuid=cf_uuid(uid))
        self._owners[uid] = number, reference.id

    def remove_table(self, table: Uid, *, first: int = 0) -> None:
        """Remove the formula owners of a table, or only those from the number ``first`` on."""
        span = range(table[0] + first, table[0] + OWNER_SPAN)
        self._remove_owners({uid for uid in self._owners if uid[1] == table[1] and uid[0] in span})

    def _remove_owners(self, gone: set[Uid]) -> None:
        targets = {self._owners[uid][1] for uid in gone}
        numbers = {self._owners.pop(uid)[0] for uid in gone}
        tracker = self._store.edit(self.identifier).dependencies
        kept = [r.id for r in tracker.formula_holders if r.id not in targets]
        del tracker.formula_holders[:]
        for identifier in kept:
            tracker.formula_holders.add(id=identifier)
        for entry in [e for e in tracker.holder_uuids.holders if e.number in numbers]:
            tracker.holder_uuids.holders.remove(entry)
        self._store.drop(*targets)

    # -- formulas -------------------------------------------------------------

    def add_chart(self, uid: Uid, sources: int) -> None:
        """Register the formula owner of a chart."""
        self._add_owner(uid, CHART_KIND, sources)

    def remove_chart(self, uid: Uid) -> None:
        self._remove_owners({uid} & self._owners.keys())

    def write(
        self,
        table: Uid,
        formulas: Iterable[tuple[int, int, Any]],
        *,
        kind: int = TABLE_KIND,
        size: tuple[int, int] | None = None,
        headers: tuple[int, int] = (0, 0),
        groups: Iterable[Uid] = (),
        find_group: FindGroup | None = None,
    ) -> None:
        """Write the graph of one formula owner.

        ``formulas`` yields (row, column, what it reads): a formula holder, or a list of
        :class:`Precedent`.

        ``size`` and ``headers`` (rows, columns) are given for the cells of a table only.
        ``groups`` are the owners of groups that formulas here refer to. ``find_group`` tells
        what a reference to a group in a formula reads.
        """
        self._add_owner(table, kind, None)
        number, identifier = self._owners[owner_uid(table, kind)]
        home = self._owners[owner_uid(table, TABLE_KIND)][0]
        holder = self._store.edit(identifier)
        old_tiles = [r.id for r in holder.cell_records.references]
        old_tiles += [r.id for r in holder.area_records.references]
        _start(holder, size, headers)
        graph = _Graph(self, holder, number, home, self.number(owner_uid(table, WATCHER_KIND)))
        graph.find_group = find_group
        for row, column, formula in formulas:
            graph.add(row, column, formula)
        graph.finish(groups, near=self.identifier)
        self._store.drop(*old_tiles)

    def errors(self, table: Uid) -> dict[tuple[int, int], str]:
        """Return why cells of a table failed in the last calculation of the app."""
        entry = self._owners.get(owner_uid(table, TABLE_KIND))
        if entry is None:
            return {}
        listed = self._store[entry[1]].errors
        found = {(e.cell.row, e.cell.column): _FLAVORS.get(e.kind, "") for e in listed.states}
        for e in listed.errors:
            text = _REASONS.get(e.details.kind)
            if text:
                found[e.cell.row, e.cell.column] = text
        return found

    def request_calculation(self) -> None:
        """Make the app calculate every formula when it opens the document."""
        calculation = self._store.edit(self.identifier)
        tiles = [t for _, identifier in self._owners.values() for t in self._store[identifier].cell_records.references]
        calculation.dependencies.formula_count = sum(len(self._store[tile].cells) for tile in tiles)
        # The app calculates everything when it does not know the language of the last results.
        calculation.ClearField("locale")
        calculation.ClearField("field_16")


def _spill_sizes(spilled: list[tuple[int, int, tuple[int, int]]]) -> dict[tuple[int, int], tuple[int, int]]:
    """Height and width of the block that each formula fills."""
    sizes: dict[tuple[int, int], tuple[int, int]] = {}
    for row, column, owner in spilled:
        height, width = sizes.get(owner, (1, 1))
        sizes[owner] = max(height, row - owner[0] + 1), max(width, column - owner[1] + 1)
    return sizes


def _start(holder: Any, size: tuple[int, int] | None, headers: tuple[int, int]) -> None:
    """Empty the graph of a formula owner and tell it the size of its table."""
    for name in _GRAPH_FIELDS:
        holder.ClearField(name)
        getattr(holder, name).SetInParent()
    total = body = _NOWHERE
    if size is not None:
        total = {
            "first_column": 0,
            "first_row": 0,
            "last_column": size[1] - 1,
            "last_row": size[0] - 1,
        }
        body = total | {"first_column": headers[1], "first_row": headers[0]}
    for spans in (holder.whole_columns, holder.whole_rows):
        spans.table_area.CopyFrom(new("CellRectangle", **total))
        spans.body_area.CopyFrom(new("CellRectangle", **body))


class _Graph:
    """Collects what the formulas of one owner read, then stores it."""

    def __init__(self, engine: CalculationEngine, holder: Any, number: int, home: int, watcher: int | None) -> None:
        self._engine, self._holder = engine, holder
        self._number, self._home, self._watcher = number, home, watcher
        self._records: list[Any] = []
        self._ranges: dict[int, Any] = {}
        self._clock: dict[int, list[int]] = {}
        self._dice: dict[int, list[int]] = {}
        self._spilled: list[tuple[int, int, tuple[int, int]]] = []
        self._groups: dict[Uid, None] = {}
        self.find_group: FindGroup | None = None

    def add(self, row: int, column: int, formula: Any) -> None:
        record = new("FormulaCell", column=column, row=row, inputs={})
        self._records.append(record)
        if isinstance(formula, list):
            self._add_precedents(record, formula)
            return
        if owner := spill_owner(formula):
            self._spilled.append((row, column, owner))
        found = list(precedents(formula, row, column))
        for reference in group_references(formula) if self.find_group else ():
            cells = self.find_group(reference)  # type: ignore[misc]
            found += [cell for cell in cells if cell not in found]
            self._groups.update((cell.table, None) for cell in cells if cell.table)
        self._add_precedents(record, found)
        self._add_volatile(record, functions_used(formula))

    def _add_precedents(self, record: Any, items: Iterable[Precedent]) -> None:
        edges = record.inputs
        columns_read: dict[int, list[tuple[int, int]]] = {}
        rows_read: dict[int, list[tuple[int, int]]] = {}
        for item in items:
            target = self._home if item.table is None else self._engine.number(item.table)
            if target is None or (item.top is None and item.left is None):
                continue
            if item.top is None:
                columns_read.setdefault(target, []).append((item.left, item.right))  # type: ignore[arg-type]
            elif item.left is None:
                rows_read.setdefault(target, []).append((item.top, item.bottom))  # type: ignore[arg-type]
            elif item.top != item.bottom or item.left != item.right:
                self._add_range(record, target, item)
            elif target == self._number:
                edges.rows.append(item.top)
                edges.columns.append(item.left)
            else:
                _outside_edge(edges, target, item.top, item.left)
        _add_spans(self._holder.whole_columns, record.row, record.column, columns_read)
        _add_spans(self._holder.whole_rows, record.row, record.column, rows_read)

    def _add_range(self, record: Any, target: int, item: Precedent) -> None:
        tile = self._ranges.get(target)
        if tile is None:
            tile = self._ranges[target] = new("FormulaAreas", holder_number=target)
        rect = tile.areas.add(cell={"column": record.column, "row": record.row}).area
        rect.first_cell.column, rect.first_cell.row = item.left, item.top
        width, height = item.right - item.left + 1, item.bottom - item.top + 1  # type: ignore[operator]
        rect.size.SetInParent()
        if width != 1:
            rect.size.columns = width
        if height != 1:
            rect.size.rows = height

    def _add_volatile(self, record: Any, used: set[int]) -> None:
        """Link a formula to the clock, the dice and the places of cells, if it depends on them."""
        edges, watcher = record.inputs, self._watcher
        for volatile, cells, ghost in ((VOLATILE_TIME, self._clock, _CLOCK), (VOLATILE_RANDOM, self._dice, _DICE)):
            if used & volatile:
                cells.setdefault(record.column, []).append(record.row)
                if watcher is not None:
                    _outside_edge(edges, watcher, *ghost)
        if used & PLACE_FUNCTIONS:
            record.inputs_found_by_calculating = True
            if watcher is not None:
                _outside_edge(edges, watcher, *_GEOMETRY)

    def finish(self, groups: Iterable[Uid], near: int) -> None:
        holder, store = self._holder, self._engine._store
        _write_cells(holder.special_cells.uses_time, self._clock)
        _write_cells(holder.special_cells.uses_chance, self._dice)
        for owner in (*groups, *self._groups):
            self._refer_to_group(owner)
        tiles: dict[tuple[int, int], list[Any]] = {}
        for record in self._records:
            tiles.setdefault((record.row // _TILE_ROWS, record.column // _TILE_COLUMNS), []).append(record)
        for (down, across), covered in sorted(tiles.items()):
            tile = new(
                "FormulaCellBlock",
                holder_number=self._number,
                first_column=across * _TILE_COLUMNS,
                first_row=down * _TILE_ROWS,
                cells=covered,
            )
            holder.cell_records.references.add().CopyFrom(store.add(tile, near=near))
        for (row, column), (height, width) in _spill_sizes(self._spilled).items():
            spill = holder.spilled_results.areas.add(first_cell={"column": column, "row": row})
            spill.size.columns, spill.size.rows = width, height
        for tile in self._ranges.values():
            holder.area_records.references.add().CopyFrom(store.add(tile, near=near))

    def _refer_to_group(self, owner: Uid) -> None:
        number = self._engine.number(owner)
        cells: dict[int, list[int]] = {}
        for record in self._records:
            if number in record.inputs.other_holder_numbers:
                cells.setdefault(record.column, []).append(record.row)
        if cells:
            refs = self._holder.uuid_uses.uuids
            _write_cells(refs.add(uuid={"low": owner[0], "high": owner[1]}).cells, cells)


def _outside_edge(edges: Any, owner: int, row: int, column: int) -> None:
    edges.other_holder_numbers.append(owner)
    edges.other_rows.append(row)
    edges.other_columns.append(column)


def _add_spans(target: Any, row: int, column: int, read: dict[int, list[tuple[int, int]]]) -> None:
    if not read:
        return
    entry = target.cells.add(cell={"column": column, "row": row})
    for owner, spans in read.items():
        context = entry.uses.add(holder_number=owner, includes_headers=0)
        for first, last in spans:
            extent = context.lines.add(first=first)
            if last != first:
                extent.last = last


def _write_cells(target: Any, cells: dict[int, list[int]]) -> None:
    for column, rows in sorted(cells.items()):
        entry = target.columns.add(column=column, rows={})
        for row in sorted(rows):
            entry.rows.ranges.add(first=row)
