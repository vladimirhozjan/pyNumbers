"""Joins tables with the calculation: gives it the cells and takes back the results."""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Iterator
from decimal import Decimal
from functools import cached_property
from typing import TYPE_CHECKING, Any

from ..calculation import Calculator, Market, Sheet
from ..calculation.summary import summary_of
from ..calculation.values import CalcError, Shown
from ..coordinates import Area
from ..core.locales import speaking
from ..display import decimal
from ..formats import Format, Number, Text
from ..formula import render
from ..formula.names import Uid
from ..formula.references import spill_owner
from ..values import CellError
from . import cellcodec as codec
from .categories import group_owner, group_rows, grouping_of, is_grouped, summary_codes, target_group
from .data import SLOT_OF_KIND, TableData
from .grouping import GROUP_NAME, column_positions, key, summary_name
from .pivot_build import source_copy
from .pivot_lookup import pivot_value

if TYPE_CHECKING:
    from ..context import Context

Place = tuple[int, int]
_QUOTED = re.compile(r"""("(?:[^"]|"")*"|'(?:[^']|'')*')""")
_SIGN = {"*": "×", "/": "÷", "<=": "≤", ">=": "≥", "<>": "≠"}
_SIGNS = re.compile("<=|>=|<>|[*/]")
_PLAIN_KINDS = (codec.NUMBER, codec.CURRENCY)
# Bits of a cell that say nothing about how its value is shown: value, styles, rules, comment.
_NO_FORMAT = 0x1 | 0x20 | 0x40 | 0x80 | 0x100 | 0x80000


class TableSource:
    """One table as :class:`pynumbers.calculation.calculator.Source`."""

    def __init__(self, context: Context, data: TableData) -> None:
        self._context, self._data = context, data
        self.uid: Uid = data.uid
        self.rows, self.columns, self.is_pivot = data.rows, data.columns, data.is_locked
        self._formats: dict[int, Format | None] = {}

    @property
    def body(self) -> Area:
        model = self._data.model
        last = max(self.rows - model.footer_row_count, 1) - 1
        top, left = min(model.header_row_count, last), min(model.header_column_count, self.columns - 1)
        return Area(top, left, last, self.columns - 1)

    @property
    def names(self) -> Any:
        return self._data.names

    def value(self, row: int, column: int) -> Any:
        cell = self._data.grid.get(row, column)
        if cell is None:
            return None
        if type(cell) is bytes and cell[1] in _PLAIN_KINDS and not codec.raw_flags(cell) & ~_NO_FORMAT:
            number = codec.raw_number(cell)
            return number if type(number) is int else decimal(number)
        value = self._data.value(row, column)
        if isinstance(value, CellError):
            return CalcError(value.message or "error")
        if type(value) is float:
            value = decimal(value)
        return self._with_format(value, row, column)

    def _with_format(self, value: Any, row: int, column: int) -> Any:
        if type(value) not in (int, Decimal, dt.datetime, dt.timedelta):
            return value
        form = self._format(row, column)
        return value if form is None else Shown(value, form)

    def _format(self, row: int, column: int) -> Format | None:
        cell = self._data.grid.read(row, column)
        slot = SLOT_OF_KIND.get(cell.format_kind) if cell else None
        key = getattr(cell, slot) if slot else None
        if key is None:
            return None
        if key not in self._formats:
            form = self._data.shown_format(row, column)
            is_plain = form is None or isinstance(form, Text) or form == Number()
            self._formats[key] = None if is_plain else form
        return self._formats[key]

    def chosen(self, value: Any, row: int, column: int) -> Any:
        """Give a result the format that the user chose for its cell."""
        cell = self._data.grid.read(row, column)
        if cell is None or not cell.explicit:
            return value
        return self._with_format(value.value if type(value) is Shown else value, row, column)

    def _all_formulas(self) -> Iterator[tuple[int, int, Any, Place | None]]:
        owners: dict[int, Place | None] = {}
        for row, column, record in self._data.formulas():
            if id(record) not in owners:
                owners[id(record)] = spill_owner(record)
            yield row, column, record, owners[id(record)]

    @cached_property
    def _formulas(self) -> list[tuple[int, int, Any, Place | None]]:
        return list(self._all_formulas())

    def formulas(self) -> Iterator[tuple[int, int, int, Any]]:
        return ((row, column, id(record), record) for row, column, record, owner in self._formulas if owner is None)

    @cached_property
    def spilled(self) -> dict[Place, Place]:
        return {(row, column): owner for row, column, _, owner in self._formulas if owner is not None}

    def hidden_rows(self, by_hand: bool) -> set[int]:
        return self._data.hidden_lines(0) if by_hand else self._data.filtered_rows()

    @cached_property
    def group_owner(self) -> Uid | None:
        return group_owner(self._data) if is_grouped(self._data) else None

    def group_columns(self, reference: Any) -> list[int]:
        positions = column_positions(self._data)
        wanted = {key(reference.column_uuid), *(key(g.column_uuid) for g in grouping_of(self._data).columns)}
        return [positions[uid] for uid in wanted if uid in positions]

    def group_value(self, reference: Any, read: Callable[[int, int], Any], groups: dict[Any, Any]) -> Any:
        def bare(row: int, column: int) -> Any:
            value = read(row, column)
            return value.value if isinstance(value, Shown) else value

        if not groups:
            groups.update((key(g.uid), g) for g in group_rows(self._data, bare).walk() if g.uid is not None)
        group = groups.get(key(target_group(reference)))
        column = column_positions(self._data).get(key(reference.column_uuid))
        if group is None or column is None:
            raise CalcError("the formula refers to a group that is gone")
        code = summary_codes(self._data).get(key(reference.column_uuid), 0)
        if code == GROUP_NAME:
            return group.value
        return summary_of([read(row, column) for row in group.rows], summary_name(code))

    def pivot_value(self, title: str, items: list[tuple[str, Any]]) -> Any:
        copy = TableSource(self._context, source_copy(self._data))
        return pivot_value(self._data, copy.value, title, items)

    def text(self, record: Any, row: int, column: int) -> str:
        """The formula with the signs that the app shows."""
        pieces = _QUOTED.split(render(record, row, column, self.names))
        return "".join(p if i % 2 else _SIGNS.sub(lambda m: _SIGN[m[0]], p) for i, p in enumerate(pieces))

    def name(self, level: int) -> str:
        name = self._data.model.name
        return f"{self._context.names.sheet_of(self.uid)}::{name}" if level == 2 else name

    def label(self, area: Area, whole_columns: bool, whole_rows: bool) -> str | None:
        model, body = self._data.model, self.body

        def header(row: int, column: int) -> str | None:
            text = self._data.value(row, column)
            return str(text) if text is not None else None

        column = header(model.header_row_count - 1, area.left) if model.header_row_count else None
        row = header(area.top, model.header_column_count - 1) if model.header_column_count else None
        if whole_columns:
            return column if area.left == area.right else None
        if whole_rows:
            return row if area.top == area.bottom else None
        inside = body.top <= area.top <= body.bottom and area.left >= body.left
        return f"{column} {row}" if inside and column and row else None

    # -- results ---------------------------------------------------------------------------

    def store(self, sheet: Sheet) -> None:
        """Write the results into the cells."""
        data = self._data
        for (row, column), value in sheet.results.items():
            data.store_result(row, column, *_cell_value(value))
        filled = set()
        for owner, block in sheet.blocks.items():
            for down, values in enumerate(block.rows):
                for across, value in enumerate(values):
                    if down or across:
                        place = owner[0] + down, owner[1] + across
                        filled.add(place)
                        data.store_spill(owner, *place)
                        data.store_result(*place, *_cell_value(value))
        for place in self.spilled.keys() - filled:
            data.set_value(*place, None)
        data.errors = {place: str(value) for place, value in sheet.results.items() if isinstance(value, CalcError)}


def _cell_value(value: Any) -> tuple[Any, Format | None]:
    form = value.format if type(value) is Shown else None
    value = value.value if type(value) is Shown else value
    if isinstance(value, CalcError):
        return CellError(str(value)), None
    return value, form


def calculate(context: Context, market: Market) -> list[tuple[Uid, int, int, str]]:
    """Calculate all formulas. Return the cells that only the app can calculate, with the reason."""
    sources = [TableSource(context, data) for data in context.names.tables()]
    calculator = Calculator(sources, market)
    with speaking(context.locale):
        calculator.run()
    for source in sources:
        if not source.is_pivot:
            source.store(calculator.sheets[source.uid])
    return [(sheet.source.uid, *place, reason) for sheet, place, reason in calculator.left_out]
