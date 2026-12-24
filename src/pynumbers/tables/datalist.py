"""Shared value lists of a table.

Cells hold small integer keys. Strings, formats, styles and so on live once in a
list, with a count of the cells that use them.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from ..core.store import ObjectStore, new

LIST_TYPES = {
    "string": 1,
    "format": 2,
    "formula": 3,
    "style": 4,
    "formula_error": 5,
    "rich_text": 8,
    "highlighting": 9,
    "comment": 10,
    "import_warning": 11,
    "control": 12,
}


class DataList:
    """One list. ``field`` is the entry field that holds the content."""

    def __init__(self, store: ObjectStore, identifier: int, field: str) -> None:
        self._store = store
        self.identifier = identifier
        self._field = field
        self._is_reference = field in ("object", "rich_text", "comment")
        record = store[identifier]
        entries = list(record.entries)
        self._entries: dict[int, Any] = {e.key: e for e in entries}
        self._counts: dict[int, int] = {e.key: e.use_count for e in entries}
        self._next = max(record.next_key, max(self._entries, default=0) + 1)
        self._index: dict[Any, int] | None = None
        self._changed = False

    def __getitem__(self, key: int) -> Any:
        """Return the content: a string, a message, or an object identifier."""
        value = getattr(self._entries[key], self._field)
        return value.id if self._is_reference else value

    def get(self, key: int | None, default: Any = None) -> Any:
        return default if key is None or key not in self._entries else self[key]

    def __iter__(self) -> Iterator[int]:
        return iter(self._entries)

    def _token(self, content: Any) -> Any:
        return content if isinstance(content, (str, int)) else content.SerializeToString(deterministic=True)

    def acquire(self, content: Any, *, share: bool = True) -> int:
        """Add one use of ``content`` and return its key. Equal content shares one entry."""
        self._changed = True
        if share:
            if self._index is None:
                self._index = {self._token(self[key]): key for key in self._entries}
            token = self._token(content)
            key = self._index.get(token)
            if key is not None:
                self._counts[key] += 1
                return key
        key = self._next
        self._next += 1
        value = new("ObjectLink", id=content) if self._is_reference else content
        self._entries[key] = new("SharedValue", key=key, use_count=1, **{self._field: value})
        self._counts[key] = 1
        if share and self._index is not None:
            self._index[token] = key
        return key

    def retain(self, key: int) -> int:
        self._changed = True
        self._counts[key] += 1
        return key

    def release(self, key: int | None) -> bool:
        """Drop one use. Return True if that was the last one."""
        if key is None or key not in self._counts:
            return False
        self._changed = True
        self._counts[key] -= 1
        if self._counts[key] > 0:
            return False
        if self._index is not None:
            token = self._token(self[key])
            if self._index.get(token) == key:
                del self._index[token]
        del self._counts[key], self._entries[key]
        return True

    def count(self, key: int) -> int:
        return self._counts[key]

    def replace(self, key: int, content: Any) -> None:
        """Change an entry in place, for every cell that uses it."""
        self._changed = True
        self._index = None
        self._entries[key] = new("SharedValue", key=key, use_count=self._counts[key], **{self._field: content})

    def flush(self) -> None:
        if not self._changed:
            return
        entries = []
        for key, entry in self._entries.items():
            entry.use_count = self._counts[key]
            entries.append(entry)
        record = self._store.edit(self.identifier)
        merged = type(record)(kind=record.kind, next_key=self._next, entries=entries)
        if record.HasField("field_5"):
            merged.field_5 = record.field_5
        record.CopyFrom(merged)
        self._entries = {e.key: e for e in record.entries}
        self._changed = False
