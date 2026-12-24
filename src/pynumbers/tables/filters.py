"""Filters: rules that hide rows. Numbers applies them when it opens the document."""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from .. import when
from ..coordinates import column_name
from ..core.schema import new, stored
from ..when import Condition
from . import predicates

if TYPE_CHECKING:
    from .data import TableData, Value
    from .table import Table

# In the graph, the filter of a row stands in this column. The formulas of all rules are relative to it.
_HOST_COLUMN = 1


class Filters:
    """The filter rules of a table.

    Rules of one column are alternatives: a row stays if any of them holds. ``match_all``
    says whether a row must pass every column or just one.
    """

    __slots__ = ("_data", "_store", "_table")

    def __init__(self, table: Table) -> None:
        self._table = table
        self._data = table._data
        self._store = table._data.store

    @property
    def _set(self) -> int:
        states = self._data.model.hidden_lines.lines
        return states.rows.filters.id

    def __iter__(self) -> Iterator[tuple[str, Condition]]:
        """Yield (column letters, condition) of each rule."""
        record = self._store[self._set]
        for rule in record.filters:
            offset = rule.test.tested_cell.cell.column
            column = offset + _HOST_COLUMN
            condition = predicates.from_record(rule.test, lambda r, c, at=column: self._table[r, c + at])
            yield column_name(column), condition

    def __len__(self) -> int:
        return len(self._store[self._set].filters)

    @property
    def enabled(self) -> bool:
        return stored(self._store[self._set], "enabled", True)

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._store.edit(self._set).enabled = value
        self._changed()

    @property
    def match_all(self) -> bool:
        return self._store[self._set].field_1 == 0

    @match_all.setter
    def match_all(self, value: bool) -> None:
        self._store.edit(self._set).field_1 = int(not value)
        self._changed()

    def add(self, column: str | int, *conditions: Condition) -> None:
        """Show only rows whose cell in ``column`` meets one of the conditions."""
        if not conditions:
            raise ValueError("a filter needs a condition")
        for condition in conditions:
            if not isinstance(condition, Condition):
                raise TypeError(f"filter by conditions such as when.equal({condition!r}), or use filters.show_only()")
        groups = self._groups()
        groups.append((self._table._column(column), list(conditions)))
        self._write(groups)

    def show_only(self, column: str | int, *values: Value) -> None:
        """Show only rows with one of these values in ``column``, like the app's Quick Filter.

        ``None`` stands for empty cells.
        """

        def condition(value: Value) -> Condition:
            if isinstance(value, bool):
                return when.is_true() if value else when.is_false()
            return when.blank() if value is None else when.equal(value)

        self.add(column, *map(condition, values))

    def clear(self) -> None:
        self._write([])

    def _groups(self) -> list[tuple[int, list[Condition]]]:
        record = self._store[self._set]
        rules = list(self)
        offsets = [*record.group_starts, len(rules)]
        found = []
        for begin, end in itertools.pairwise(offsets):
            if begin < end:
                found.append((self._table._column(rules[begin][0]), [c for _, c in rules[begin:end]]))
        return found

    def _write(self, groups: list[tuple[int, list[Condition]]]) -> None:
        record = self._store.edit(self._set)
        record.ClearField("filters")
        record.ClearField("old_filter")
        record.group_starts[:] = [0]
        record.enabled = bool(groups)
        record.field_4 = int(
            any(condition.name in predicates.FILTER_ONLY for _, conditions in groups for condition in conditions)
        )
        for column, conditions in groups:
            for condition in conditions:
                host = 0, _HOST_COLUMN
                predicate = predicates.to_record(condition, self._data.uid, host, (0, column), highlighting=False)
                record.filters.add().test.CopyFrom(predicate)
            record.group_starts.append(len(record.filters))
        self._changed()

    def _changed(self) -> None:
        self._data.values_changed = True
        self._data.filters_changed = True


def filter_formulas(data: TableData) -> Iterator[tuple[int, int, Any]]:
    """Yield what the filter of each row reads, for the graph: the formulas of all rules in one."""
    states = data.model.hidden_lines.lines
    record = data.store[states.rows.filters]
    if stored(record, "enabled", True):
        every = new("Formula")
        for rule in record.filters:
            every.tokens.tokens.extend(rule.test.formula.tokens.tokens)
        if record.filters:
            for row in range(data.rows):
                yield row, _HOST_COLUMN, every
