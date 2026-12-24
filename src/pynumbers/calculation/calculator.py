"""Calculates all formulas of a document in the right order.

A formula first waits for the formulas that it names. References found only while it runs
(INDIRECT, OFFSET, headers of a whole column) interrupt it: the cell is calculated and the
formula starts again. A formula that waits for itself is circular.

A result with several values fills the cells next to the formula. Which cells these are
is known only at the end, so the calculation repeats until they stay the same.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal, localcontext
from typing import Any, Protocol

from ..coordinates import Area
from ..errors import FormulaError
from ..formats import Currency
from ..formula.functions import FUNCTION_IDS
from ..formula.names import Uid
from ..formula.parser import parse
from ..formula.references import Precedent, functions_used, precedents
from . import values
from .compiler import Code, compile_formula
from .market import Market
from .scope import Cells, Reference, Scope, value_of
from .values import Array, CalcError, NeedsApp, Shown, result_value

_ROUNDS = 12
_KEPT_VALUES = 2_000_000  # In blocks that formulas may read again.
_NOTHING = object()
Place = tuple[int, int]


class Source(Protocol):
    """What the calculator asks of a table."""

    uid: Uid
    rows: int
    columns: int
    is_pivot: bool
    body: Area

    def value(self, row: int, column: int) -> Any:
        """Return the stored value; a formatted one as :class:`Shown`."""

    def formulas(self) -> Any:
        """Yield (row, column, key of the formula, record)."""

    def chosen(self, value: Any, row: int, column: int) -> Any:
        """Give a result the format that the user chose for its cell."""

    spilled: dict[Place, Place]
    """Cells that a formula filled the last time, with the cell of that formula."""

    def hidden_rows(self, by_hand: bool) -> set[int]: ...

    group_owner: Uid | None
    """What formulas call the groups of this table, if it has categories."""

    def group_columns(self, reference: Any) -> list[int]:
        """Columns whose values the summary of a group needs."""

    def group_value(self, reference: Any, read: Callable[[int, int], Any], groups: dict[Any, Any]) -> Any:
        """Calculate the summary of a group. ``groups`` keeps the groups for the next time."""

    def pivot_value(self, title: str, items: list[tuple[str, Any]]) -> Any:
        """Return a summary from a pivot table."""

    def text(self, record: Any, row: int, column: int) -> str: ...

    def label(self, area: Area, whole_columns: bool, whole_rows: bool) -> str | None: ...

    def name(self, level: int) -> str: ...

    names: Any


class _Waiting(Exception):
    def __init__(self, sheet: Sheet, places: list[Place]) -> None:
        self.sheet, self.places = sheet, places


class Sheet(Cells):
    """One table during the calculation."""

    def __init__(self, source: Source) -> None:
        self.source = source
        self.rows, self.columns, self.is_pivot = source.rows, source.columns, source.is_pivot
        body = source.body
        self.body = body.top, body.left, body.bottom, body.right
        self.formulas: dict[Place, tuple[int, Any]] = {
            (row, column): (key, record) for row, column, key, record in source.formulas()
        }
        self.codes: dict[int, Code] = {}
        self.spills = _blocks(source.spilled)
        self.stored: dict[Place, Any] = {}
        self.derived = source.spilled.keys()
        self.start({})

    def start(self, spills: dict[Place, Place]) -> None:
        """Forget all results. ``spills`` are the blocks that formulas filled last time."""
        self.results: dict[Place, Any] = {}
        self.blocks: dict[Place, Array] = {}
        self.read_blocks: dict[tuple[int, int, int, int], Array] = {}
        self.kept_values = 0
        self.groups: dict[Any, Any] = {}
        self.lines: dict[int, list[Any]] = {}
        self.gaps: dict[int, int] = {}
        self.pending: dict[int, set[int]] = {}
        for row, column in self.formulas:
            self.pending.setdefault(column, set()).add(row)
        self.owners = {
            cell: place for place, size in spills.items() for cell in _block(place, size) if cell != place
        }  # fmt: skip

    def load(self, place: Place) -> Any:
        """The value of a cell without a formula."""
        value = self.stored.get(place, _NOTHING)
        if value is _NOTHING:
            value = self.stored[place] = None if place in self.derived else self.source.value(*place)
        return value

    def read(self, row: int, column: int) -> Any:
        place = row, column
        value = self.results.get(place, _NOTHING)
        if value is not _NOTHING:
            return value
        if place in self.formulas:
            raise _Waiting(self, [place])
        owner = self.owners.get(place)
        if owner is not None:
            if owner not in self.results:
                raise _Waiting(self, [owner])
            block = self.blocks.get(owner)
            down, across = row - owner[0], column - owner[1]
            return block.rows[down][across] if block and down < block.height and across < block.width else None
        return self.load(place)

    def waiting(self, top: int, left: int, bottom: int, right: int) -> list[Place]:
        """Formulas of a block that have no result yet."""
        found = []
        for column in range(left, right + 1):
            rows = self.pending.get(column)
            if rows:
                if len(rows) < bottom - top:
                    found += [(row, column) for row in rows if top <= row <= bottom]
                else:
                    found += [(row, column) for row in range(top, bottom + 1) if row in rows]
        return found

    def read_block(self, top: int, left: int, bottom: int, right: int) -> Array:
        place = top, left, bottom, right
        found = self.read_blocks.get(place)
        if found is None:
            waiting = self.waiting(*place)
            if waiting:
                raise _Waiting(self, waiting)
            columns = [self._column(column, top, bottom) for column in range(left, right + 1)]
            found = Array(list(map(list, zip(*columns, strict=True))))
            self.kept_values += len(columns) * (bottom - top + 1)
            if self.kept_values > _KEPT_VALUES:
                self.read_blocks.clear()
                self.kept_values = 0
            self.read_blocks[place] = found
        return found

    def _column(self, column: int, top: int, bottom: int) -> list[Any]:
        """A part of a column. Every value is looked up once and then copied."""
        line = self.lines.get(column)
        if line is None:
            line = self.lines[column] = [_NOTHING] * self.rows
            self.gaps[column] = self.rows
        if self.gaps[column]:
            for row in range(top, bottom + 1):
                if line[row] is _NOTHING:
                    line[row] = self.read(row, column)
                    self.gaps[column] -= 1
        return line[top : bottom + 1]

    def hidden_rows(self, by_hand: bool) -> set[int]:
        return self.source.hidden_rows(by_hand)

    def uses(self, function: str, row: int, column: int) -> bool:
        """Tell whether the formula of a cell calls a function."""
        entry = self.formulas.get((row, column))
        return entry is not None and FUNCTION_IDS[function] in functions_used(entry[1])

    def finish(self, place: Place, value: Any) -> None:
        self.results[place] = value
        rows = self.pending.get(place[1])
        if rows:
            rows.discard(place[0])


def _blocks(spilled: dict[Place, Place]) -> dict[Place, Place]:
    """Sizes of the blocks: cell of the formula → height and width."""
    sizes: dict[Place, Place] = {}
    for (row, column), owner in spilled.items():
        height, width = sizes.get(owner, (1, 1))
        sizes[owner] = max(height, row - owner[0] + 1), max(width, column - owner[1] + 1)
    return sizes


def _block(place: Place, size: Place) -> list[Place]:
    return [(place[0] + r, place[1] + c) for r in range(size[0]) for c in range(size[1])]


class Calculator:
    """Implements :class:`~pynumbers.calculation.scope.Book`."""

    def __init__(self, sources: list[Source], market: Market | None = None) -> None:
        self.market = market or Market()
        self.sheets = {source.uid: Sheet(source) for source in sources}
        self._grouped = {source.group_owner: self.sheets[source.uid] for source in sources if source.group_owner}
        self._now = values.now()
        self.left_out: list[tuple[Sheet, Place, str]] = []
        """Cells that only the app can calculate, with the reason."""

    # -- the run -------------------------------------------------------------------------------

    def run(self) -> None:
        spills = {uid: sheet.spills for uid, sheet in self.sheets.items()}
        with localcontext() as context:
            context.prec = 34
            for _ in range(_ROUNDS):
                self.left_out.clear()
                for uid, sheet in self.sheets.items():
                    sheet.start(spills[uid])
                for sheet in self.sheets.values():
                    for place in sheet.formulas:
                        if place not in sheet.results:
                            self._settle(sheet, place)
                found = {
                    uid: {place: (block.height, block.width) for place, block in sheet.blocks.items()}
                    for uid, sheet in self.sheets.items()
                }
                if found == spills:
                    break
                spills = found
        for uid, sheet in self.sheets.items():
            sheet.spills = spills[uid]

    def _settle(self, sheet: Sheet, place: Place) -> None:
        """Calculate one formula, and before it all that it waits for."""
        stack, started = [(sheet, place)], set()
        while stack:
            home, at = stack[-1]
            if at in home.results:
                stack.pop()
                continue
            mark = id(home), at
            waiting: list[tuple[Sheet, Place]] = []
            if mark not in started:
                started.add(mark)
                waiting = self._named(home, at)
            if not waiting:
                try:
                    self._calculate(home, at)
                    stack.pop()
                    started.discard(mark)
                    continue
                except _Waiting as wait:
                    waiting = [(wait.sheet, p) for p in wait.places]
            if any((id(s), p) in started for s, p in waiting):
                home.finish(at, CalcError("the formula refers to itself"))
                stack.pop()
                started.discard(mark)
            else:
                stack += waiting

    def _named(self, sheet: Sheet, place: Place) -> list[tuple[Sheet, Place]]:
        """Formulas without a result that the formula names."""
        found: list[tuple[Sheet, Place]] = []
        for item in precedents(sheet.formulas[place][1], *place):
            target = sheet if item.table is None else self.sheets.get(item.table)
            if target is None:
                continue
            top, left, bottom, right = _within(item, target)
            found += [(target, p) for p in target.waiting(top, left, bottom, right)]
        return found

    def _calculate(self, sheet: Sheet, place: Place) -> None:
        key, record = sheet.formulas[place]
        code = sheet.codes.get(key)
        if code is None:
            code = sheet.codes[key] = compile_formula(record, self.sheets.get)
        try:
            value = value_of(code(Scope(self, sheet, *place)))
            if type(value) is Array:
                value = self._spill(sheet, place, value)
            if isinstance(value, CalcError):
                raise value
            result: Any = sheet.source.chosen(_kept(value), *place)
        except CalcError as error:
            result = error
        except NeedsApp as error:
            self.left_out.append((sheet, place, str(error)))
            result = sheet.source.value(*place)
        except (ArithmeticError, ValueError, RecursionError):
            result = CalcError("the numbers are out of bounds")
        sheet.finish(place, result)

    def _spill(self, sheet: Sheet, place: Place, block: Array) -> Any:
        """Put an array into the cells from the formula on. All but the first must be free."""
        size = block.height, block.width
        if not all(size):
            raise CalcError("the result is empty")
        if place[0] + size[0] > sheet.rows or place[1] + size[1] > sheet.columns:
            raise CalcError("the result does not fit into the table")
        if size != (1, 1):
            taken = {
                cell for other, found in sheet.blocks.items() for cell in _block(other, (found.height, found.width))
            }
            for cell in _block(place, size)[1:]:
                if cell in sheet.formulas or cell in taken or sheet.load(cell) is not None:
                    raise CalcError("other cells are in the way of the result")
            sheet.blocks[place] = Array(
                [[x if isinstance(x, CalcError) else _kept(x) for x in row] for row in block.rows]
            )
        return block.rows[0][0]

    # -- what functions ask ----------------------------------------------------------------------------

    def now(self) -> dt.datetime:
        return self._now

    def pivot_value(self, cells: Cells, title: str, items: list[tuple[str, Any]]) -> Any:
        return self.sheets[cells.source.uid].source.pivot_value(title, items)  # type: ignore[attr-defined]

    def group(self, reference: Any) -> Any:
        sheet = self._grouped.get((reference.grouping_uuid.low, reference.grouping_uuid.high))
        if sheet is None:
            raise CalcError("the formula refers to categories that are gone")
        top, _, bottom, _ = sheet.body
        waiting = [p for c in sheet.source.group_columns(reference) for p in sheet.waiting(top, c, bottom, c)]
        if waiting:
            raise _Waiting(sheet, waiting)
        return sheet.source.group_value(reference, sheet.read, sheet.groups)

    def refer(self, text: str, scope: Scope) -> Any:
        """Read the text of a reference, for INDIRECT."""
        sheet = scope.cells
        assert isinstance(sheet, Sheet)
        try:
            record = parse(text, scope.row, scope.column, sheet.source.names)
        except (FormulaError, ValueError):
            raise CalcError(f"“{text}” is not a reference") from None
        found = compile_formula(record, self.sheets.get)(scope)
        if type(found) is not Reference:
            raise CalcError(f"“{text}” is not a reference")
        return found

    def table_name(self, cells: Any, level: int) -> str:
        return cells.source.name(level)

    def label(self, cells: Reference, plain: bool) -> str:
        area = Area(cells.top, cells.left, cells.bottom, cells.right)
        named = cells.whole_columns or cells.whole_rows or cells.height * cells.width == 1
        found = cells.cells.source.label(area, cells.whole_columns, cells.whole_rows) if named and not plain else None  # type: ignore[attr-defined]
        return found or cells.address()

    def formula(self, cells: Any, row: int, column: int) -> str | None:
        entry = cells.formulas.get((row, column))
        return None if entry is None else cells.source.text(entry[1], row, column)

    def spill(self, cells: Any, row: int, column: int) -> Place:
        cells.read(row, column)
        block = cells.blocks.get((row, column))
        if (row, column) not in cells.formulas:
            raise CalcError("the cell has no formula that fills cells")
        return (block.height, block.width) if block else (1, 1)


def _within(item: Precedent, sheet: Sheet) -> tuple[int, int, int, int]:
    """The cells of a precedent; of whole columns and rows only the body."""
    top, left, bottom, right = sheet.body
    return (
        top if item.top is None else item.top,
        left if item.left is None else item.left,
        bottom if item.bottom is None else item.bottom,
        right if item.right is None else item.right,
    )


def _kept(value: Any) -> Any:
    """What a cell keeps of a result: 15 digits, and the format that came with it."""
    result = result_value(value)
    if type(value) is not Shown or value.fades or type(result) not in (int, Decimal, dt.datetime, dt.timedelta):
        return result
    form = value.format
    if isinstance(form, Currency) and form.decimals is None:
        form = replace(form, decimals=2)
    return Shown(result, form)
