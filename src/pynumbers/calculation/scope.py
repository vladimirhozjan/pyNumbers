"""What a formula sees while it is calculated: cells, ranges and named values."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any, Protocol

from ..coordinates import column_name
from .market import Market
from .values import Array, CalcError


class Cells(Protocol):
    """One table, as the calculation needs it."""

    rows: int
    columns: int
    is_pivot: bool
    body: tuple[int, int, int, int]  # First row and column, last row and column without headers and footers.

    def read(self, row: int, column: int) -> Any:
        """Return the value of a cell, or an error as a value."""

    def read_block(self, top: int, left: int, bottom: int, right: int) -> Array: ...

    def hidden_rows(self, by_hand: bool) -> set[int]:
        """Rows hidden by a filter, and also those hidden by hand if asked."""


class Book(Protocol):
    """The document, as functions such as INDIRECT need it."""

    market: Market

    def refer(self, text: str, scope: Scope) -> Any:
        """Read the text of a reference."""

    def table_name(self, cells: Cells, level: int) -> str:
        """Return ``Table`` (level 1) or ``Sheet::Table`` (level 2), quoted where needed."""

    def label(self, cells: Reference, plain: bool) -> str:
        """Return the name of a cell, column or row by its headers, or its plain address."""

    def formula(self, cells: Cells, row: int, column: int) -> str | None: ...

    def spill(self, cells: Cells, row: int, column: int) -> tuple[int, int]:
        """Return the height and width of the block that a formula fills."""

    def group(self, reference: Any) -> Any:
        """Return the summary of a column in a group of a table with categories."""

    def pivot_value(self, cells: Cells, title: str, items: list[tuple[str, Any]]) -> Any:
        """Return a summary from a pivot table: of all, or of the group that the items name."""

    def now(self) -> Any: ...


class Scope:
    """The cell that holds the formula, and the names that LET and LAMBDA gave to values."""

    __slots__ = ("book", "cells", "column", "names", "row")

    def __init__(self, book: Book, cells: Cells, row: int, column: int, names: dict[int, Any] | None = None) -> None:
        self.book, self.cells, self.row, self.column = book, cells, row, column
        self.names = names or {}

    def bind(self, names: dict[int, Any]) -> Scope:
        return Scope(self.book, self.cells, self.row, self.column, self.names | names)


class Reference:
    """A block of cells. An axis that is taken whole counts headers only where it is asked for."""

    __slots__ = ("bottom", "cells", "left", "right", "top", "whole_columns", "whole_rows")

    def __init__(self, cells: Cells, top: int | None, left: int | None, bottom: int | None, right: int | None) -> None:
        self.cells = cells
        self.whole_columns, self.whole_rows = top is None, left is None
        self.top, self.bottom = (0, cells.rows - 1) if top is None or bottom is None else (top, bottom)
        self.left, self.right = (0, cells.columns - 1) if left is None or right is None else (left, right)
        if not (0 <= self.top <= self.bottom < cells.rows and 0 <= self.left <= self.right < cells.columns):
            raise CalcError("the reference is outside the table")

    @property
    def height(self) -> int:
        return self.bottom - self.top + 1

    @property
    def width(self) -> int:
        return self.right - self.left + 1

    def inner(self) -> tuple[int, int, int, int]:
        """The block without the headers and footers that a whole column or row passes."""
        top, left, bottom, right = self.cells.body
        return (
            top if self.whole_columns else self.top,
            left if self.whole_rows else self.left,
            bottom if self.whole_columns else self.bottom,
            right if self.whole_rows else self.right,
        )

    def get(self) -> Any:
        """The value of one cell, or an array."""
        top, left, bottom, right = self.inner()
        if top == bottom and left == right:
            value = self.cells.read(top, left)
            if isinstance(value, CalcError):
                raise value
            return value
        return self.cells.read_block(top, left, bottom, right)

    def array(self, full: bool = False) -> Array:
        """All values as rows; ``full`` keeps headers and footers."""
        block = (self.top, self.left, self.bottom, self.right) if full else self.inner()
        return self.cells.read_block(*block)

    def part(self, top: int, left: int, height: int, width: int) -> Reference:
        """A block inside or near this one, counted from its first cell."""
        top, left = self.top + top, self.left + left
        return Reference(self.cells, top, left, top + height - 1, left + width - 1)

    def address(self) -> str:
        if self.whole_columns:
            first, last = column_name(self.left), column_name(self.right)
            return first if first == last else f"{first}:{last}"
        if self.whole_rows:
            return f"{self.top + 1}:{self.bottom + 1}"
        first = f"{column_name(self.left)}{self.top + 1}"
        last = f"{column_name(self.right)}{self.bottom + 1}"
        return first if first == last else f"{first}:{last}"


def overlap(a: Reference, b: Reference) -> Reference:
    top, left = max(a.top, b.top), max(a.left, b.left)
    bottom, right = min(a.bottom, b.bottom), min(a.right, b.right)
    if a.cells is not b.cells or top > bottom or left > right:
        raise CalcError("the ranges have no cell in common")
    return Reference(a.cells, top, left, bottom, right)


class Union:
    """Several blocks of cells, as in ``(A1:A2,C1)``."""

    __slots__ = ("parts",)

    def __init__(self, parts: list[Reference]) -> None:
        self.parts = parts


class Lambda:
    """A function made by LAMBDA."""

    __slots__ = ("body", "scope", "symbols")

    def __init__(self, scope: Scope, symbols: list[int], body: Callable[[Scope], Any]) -> None:
        self.scope, self.symbols, self.body = scope, symbols, body

    def __call__(self, *args: Any) -> Any:
        if len(args) > len(self.symbols):
            raise CalcError("the LAMBDA has fewer parameters")
        return self.body(self.scope.bind(dict(zip(self.symbols, args, strict=False))))


def value_of(value: Any) -> Any:
    """Replace a reference with what its cells hold."""
    return value.get() if type(value) is Reference else value


def array_of(value: Any, full: bool = False) -> Array:
    """Make an array of a reference, an array or a single value."""
    kind = type(value)
    if kind is Array:
        return value
    if kind is Reference:
        return value.array(full)
    if kind is Union:
        raise CalcError("one range is needed")
    return Array([[value]])


def single(value: Any) -> Any:
    """Return one value; an array of one value counts as that value."""
    value = value_of(value)
    if type(value) is Array:
        if value.height != 1 or value.width != 1:
            raise CalcError("one value is needed, not a range")
        value = value.rows[0][0]
        if isinstance(value, CalcError):
            raise value
    return value


def each(args: tuple[Any, ...]) -> Iterator[tuple[Any, bool]]:
    """Yield all values among the arguments, and whether each comes from a range."""
    for arg in args:
        kind = type(arg)
        if kind is Union:
            yield from each(tuple(arg.parts))
            continue
        if kind is Reference:
            for value in arg.array():
                yield value, True
        elif kind is Array:
            for value in arg:
                yield value, True
        else:
            yield arg, False
