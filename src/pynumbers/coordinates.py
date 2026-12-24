"""A1-style cell addresses. Rows and columns count from zero everywhere in Python."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import NamedTuple

_CELL = re.compile(r"\$?([A-Za-z]{1,3})\$?([1-9]\d*)")
MAX_COLUMNS, MAX_ROWS = 1000, 1_000_000


@lru_cache(maxsize=2048)
def column_name(index: int) -> str:
    """0 → ``A``, 26 → ``AA``."""
    name = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


@lru_cache(maxsize=2048)
def column_index(name: str) -> int:
    index = 0
    for char in name.upper():
        index = index * 26 + ord(char) - 64
    return index - 1


def cell_name(row: int, column: int) -> str:
    return f"{column_name(column)}{row + 1}"


def parse_cell(name: str) -> tuple[int, int]:
    match = _CELL.fullmatch(name.strip())
    if match is None:
        raise ValueError(f"not a cell address: {name!r}")
    return int(match[2]) - 1, column_index(match[1])


class Area(NamedTuple):
    """A rectangle of cells. Both ends are part of it."""

    top: int
    left: int
    bottom: int
    right: int

    @property
    def rows(self) -> int:
        return self.bottom - self.top + 1

    @property
    def columns(self) -> int:
        return self.right - self.left + 1

    @property
    def name(self) -> str:
        first = cell_name(self.top, self.left)
        last = cell_name(self.bottom, self.right)
        return first if first == last else f"{first}:{last}"

    def intersects(self, other: Area) -> bool:
        return not (
            self.right < other.left or other.right < self.left or self.bottom < other.top or other.bottom < self.top
        )

    def contains(self, row: int, column: int) -> bool:
        return self.top <= row <= self.bottom and self.left <= column <= self.right


def parse_area(name: str, rows: int, columns: int) -> Area:
    """Parse ``A1``, ``A1:C3``, ``B``, ``B:D``, ``2:2`` or ``2:5`` in a table of a given size."""
    first, _, last = name.replace("$", "").partition(":")
    first, last = first.strip(), (last or first).strip()
    if first.isdigit() and last.isdigit():
        ends = int(first) - 1, 0, int(last) - 1, columns - 1
    elif first.isalpha() and last.isalpha():
        ends = 0, column_index(first), rows - 1, column_index(last)
    else:
        ends = *parse_cell(first), *parse_cell(last)
    top, left, bottom, right = ends
    return Area(min(top, bottom), min(left, right), max(top, bottom), max(left, right))
