"""Checks of what the caller gives, with messages that say what works."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from difflib import get_close_matches
from typing import Any


def one_of(value: Any, options: Sequence[Any], what: str) -> int:
    """Return the number of an option, or say which ones there are."""
    if value not in options:
        raise ValueError(f"{what} is one of {', '.join(map(repr, options))}, not {value!r}")
    return options.index(value)


def hint(name: str, known: Iterable[str]) -> str:
    """Return ``; did you mean 'color'?`` if a known name is close, else nothing."""
    close = get_close_matches(name, list(known), 1)
    return f"; did you mean {close[0]!r}?" if close else ""
