"""Forms: sheets that show one row of a table at a time, for entry on an iPhone or iPad."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from .core.schema import new
from .formula.parser import cf_uuid
from .formula.render import uid_of
from .sheet import Sheet
from .tables.data import Input, Value

if TYPE_CHECKING:
    from .tables.table import Table


class Form(Sheet):
    """A form. Every column of its table is a field and every body row a record.

    >>> form = doc.sheets.add_form(table)
    >>> form.add({"Name": "Ana", "Age": 31})
    """

    __slots__ = ()

    @property
    def table(self) -> Table | None:
        """The table that the form fills in. Assign another one to link the form to it."""
        record = self._store[self._id]
        return self.document._table_of(uid_of(record.table)) if record.HasField("table") else None

    @table.setter
    def table(self, table: Table) -> None:
        self._check(table)
        self._store.edit(self._id).table.CopyFrom(new("UuidWords", **cf_uuid(table._data.uid)))

    @staticmethod
    def _check(table: Table) -> None:
        if not table.header_rows:
            raise ValueError("the table of a form needs a header row, for the names of the fields")
        if table.merges:
            raise ValueError("a table with merged cells cannot have a form")
        if table.pivot:
            raise ValueError("a pivot table cannot have a form")

    def _linked(self) -> Table:
        table = self.table
        if table is None:
            raise LookupError(f"the form {self.name!r} has no table; assign one to form.table")
        return table

    @property
    def fields(self) -> list[str]:
        """Names of the fields, from the last header row of the table."""
        table = self._linked()
        header = table.rows[table.header_rows - 1].cells
        return [str(cell.value) if cell.value is not None else "" for cell in header]

    @property
    def records(self) -> list[dict[str, Value]]:
        table, fields = self._linked(), self.fields
        rows = table.values[table.header_rows : table.row_count - table.footer_rows]
        return [dict(zip(fields, row, strict=True)) for row in rows]

    def add(self, record: Mapping[str, Input]) -> None:
        """Add a record at the end. Fields that are not given stay empty."""
        fields = self.fields
        unknown = record.keys() - set(fields)
        if unknown:
            raise KeyError(f"the form has no field {sorted(unknown)[0]!r}; it has {', '.join(map(repr, fields))}")
        self._linked().append([record.get(name) for name in fields])

    def __repr__(self) -> str:
        return f"<Form {self.name!r}>"
