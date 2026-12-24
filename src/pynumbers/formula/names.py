"""How formulas name tables, rows and columns."""

from __future__ import annotations

import re
from typing import Any, Protocol

# Characters that end an unquoted name.
_PLAIN = re.compile(r"[^\W\d][\w .?!]*(?<! )")
_WORD = re.compile(r"\w[\w.]*(?<!\.)")
_LIKE_CELL = re.compile(r"\$?[A-Za-z]{1,3}\$?\d+|\$?[A-Za-z]{1,3}|\d+")
Uid = tuple[int, int]


class Names(Protocol):
    """What the formula code asks from the document. ``None`` means "not found"."""

    def table_uid(self, sheet: str | None, table: str) -> Uid | None: ...

    def table_name(self, uid: Uid) -> str | None:
        """Return the shortest ``Table`` or ``Sheet::Table`` name, quoted where needed."""

    def header(self, uid: Uid | None, name: str) -> tuple[int | None, int | None] | None:
        """Look up header text and return ``(row, None)`` or ``(None, column)``."""

    def header_elsewhere(self, name: str) -> tuple[Uid, int | None, int | None] | None:
        """Look up header text that only one table of the document has: ``(table, row, column)``."""

    def group_text(self, reference: Any) -> str | None:
        """Return a reference to a group of categories in words: ``Data::$Price $North (Sum)``."""

    def group(self, sheet: str | None, table: str | None, column: str, path: list[str]) -> Any:
        """Look up a group of categories. Return what a formula stores for it."""


def quote(name: str) -> str:
    """Quote a sheet or table name if the formula syntax needs it."""
    if _PLAIN.fullmatch(name) and not _LIKE_CELL.fullmatch(name):
        return name
    return "'" + name.replace("'", "''") + "'"


def quote_word(name: str) -> str:
    """Quote a name that stands next to another one, so that it must be one word."""
    return name if _WORD.fullmatch(name) else "'" + name.replace("'", "''") + "'"


class NoNames:
    """Resolver for a formula that stands on its own."""

    def table_uid(self, sheet: str | None, table: str) -> Uid | None:
        return None

    def table_name(self, uid: Uid) -> str | None:
        return None

    def header(self, uid: Uid | None, name: str) -> tuple[int | None, int | None] | None:
        return None

    def header_elsewhere(self, name: str) -> tuple[Uid, int | None, int | None] | None:
        return None

    def group_text(self, reference: Any) -> str | None:
        return None

    def group(self, sheet: str | None, table: str | None, column: str, path: list[str]) -> Any:
        return None
