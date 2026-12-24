"""Finds tables and headers by name for formulas, over all sheets of a document."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .formula.names import Uid, quote, quote_word
from .formula.references import Precedent
from .tables.categories import (
    column_title,
    group_at,
    group_cells,
    group_owner,
    group_title,
    is_grouped,
    make_reference,
    path_to,
    summary_codes,
    target_group,
)
from .tables.data import TableData
from .tables.grouping import SUMMARY_TITLES, column_positions, key

if TYPE_CHECKING:
    from .context import Context

Place = tuple[int | None, int | None]


class DocumentNames:
    """Index of table names and header texts. It is built on first use after each change of names."""

    def __init__(self, context: Context) -> None:
        self._context = context
        self._data: dict[int, TableData] = {}
        self._tables: list[tuple[str, TableData]] | None = None
        self._headers: dict[Uid, dict[str, Place | None]] = {}

    def data_of(self, info: int) -> TableData:
        """Return the one content object of a table."""
        found = self._data.get(info)
        if found is None:
            found = self._data[info] = TableData(self._context, info)
        return found

    def opened(self) -> list[TableData]:
        return [data for info, data in self._data.items() if info in self._context.store]

    def forget(self) -> None:
        """Drop the index after a table, sheet or header changed."""
        self._tables = None
        self._headers.clear()

    def _all(self) -> list[tuple[str, TableData]]:
        if self._tables is None:
            store = self._context.store
            self._tables = [
                (self._context.sheet_record(sheet).name, self.data_of(drawable.id))
                for sheet in self._context.sheet_ids()
                for drawable in self._context.sheet_record(sheet).objects
                if store.type_name(drawable) == "TableObject"
            ]
        return self._tables

    def tables(self) -> list[TableData]:
        return [data for _, data in self._all()]

    def within(self, home: Uid) -> _Scope:
        """Return the resolver for formulas of one table."""
        return _Scope(self, home)

    def find(self, sheet: str | None, table: str, home: Uid) -> Uid | None:
        matches = [(name, data) for name, data in self._all() if data.model.name == table and sheet in (None, name)]
        if len(matches) > 1:
            here = next((name for name, data in self._all() if data.uid == home), None)
            matches = [m for m in matches if m[0] == here] or matches
        return matches[0][1].uid if matches else None

    def label(self, uid: Uid, home: Uid) -> str | None:
        found = next(((s, d) for s, d in self._all() if d.uid == uid), None)
        if found is None:
            return None
        sheet, data = found
        name = data.model.name
        if self.find(None, name, home) == uid:
            return quote(name)
        return f"{quote(sheet)}::{quote(name)}"

    def grouped(self, owner: Uid) -> TableData | None:
        """Return the table whose categories formulas know by this identifier."""
        return next((data for data in self.tables() if group_owner(data) == owner and is_grouped(data)), None)

    def group_cells(self, reference: Any) -> list[Precedent]:
        """Return what a formula reads when it refers to a group."""
        data = self.grouped(key(reference.grouping_uuid))
        return group_cells(data, reference) if data else []

    def sheet_of(self, uid: Uid) -> str:
        return next(sheet for sheet, data in self._all() if data.uid == uid)

    def headers(self, uid: Uid) -> dict[str, Place | None]:
        """Return header text → place in one table. A text that occurs twice gives None."""
        found = self._headers.get(uid)
        if found is None:
            found = self._headers[uid] = {}
            data = next((d for d in self.tables() if d.uid == uid), None)
            if data is not None:
                model = data.model
                rows, columns = model.header_row_count, model.header_column_count
                places = [(data.value(r, c), (None, c)) for r in range(rows) for c in range(data.columns)]
                places += [(data.value(r, c), (r, None)) for c in range(columns) for r in range(rows, data.rows)]
                for text, place in places:
                    if isinstance(text, str) and text:
                        found[text] = None if text in found else place
        return found


class _Scope:
    """Name resolution as seen from one table. Implements ``formula.names.Names``."""

    def __init__(self, names: DocumentNames, home: Uid) -> None:
        self._names = names
        self._home = home

    def table_uid(self, sheet: str | None, table: str) -> Uid | None:
        return self._names.find(sheet, table, self._home)

    def table_name(self, uid: Uid) -> str | None:
        return "" if uid == self._home else self._names.label(uid, self._home)

    def header(self, uid: Uid | None, name: str) -> Place | None:
        return self._names.headers(uid or self._home).get(name)

    def header_elsewhere(self, name: str) -> tuple[Uid, int | None, int | None] | None:
        found = [(data.uid, self._names.headers(data.uid).get(name)) for data in self._names.tables()]
        places = [(uid, *place) for uid, place in found if place is not None]
        return places[0] if len(places) == 1 else None

    def group_text(self, reference: Any) -> str | None:
        data = self._names.grouped(key(reference.grouping_uuid))
        column = column_positions(data).get(key(reference.column_uuid)) if data else None
        path = path_to(data, target_group(reference)) if data else None
        if data is None or column is None or path is None:
            return None
        table = self.table_name(data.uid)
        words = "::".join(quote_word(group_title(data, group)) for group in path)
        title = quote_word(column_title(data, column))
        shown = SUMMARY_TITLES.get(summary_codes(data).get(key(reference.column_uuid), 0), "No Summary")
        return f"{table}{'::' if table else ''}${title} ${words} ({shown})"

    def group(self, sheet: str | None, table: str | None, column: str, path: list[str]) -> Any:
        uid = self._home if table is None else self._names.find(sheet, table, self._home)
        data = next((d for d in self._names.tables() if d.uid == uid), None)
        if data is None or not is_grouped(data):
            return None
        index = next((c for c in range(data.columns) if column_title(data, c) == column), None)
        found = group_at(data, path)
        return None if index is None or found is None else make_reference(data, index, found)
