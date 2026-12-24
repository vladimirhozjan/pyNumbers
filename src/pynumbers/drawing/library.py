"""The shape library of the installed Numbers app: some 800 ready drawings, read from the app itself."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from functools import cache
from typing import Any, NamedTuple

from ..app import location
from ..errors import NumbersError
from . import paths


class LibraryShape(NamedTuple):
    name: str
    categories: tuple[str, ...]
    svg: str
    key: str


@cache
def library() -> dict[str, LibraryShape]:
    """Return every shape by its English name. Of two with one name, the second gets a 2: ``"Heart 2"``."""
    app = location()
    file = app and app / "Contents/Resources/shape_library.json"
    if not file or not file.exists():
        raise NumbersError("the shape library is a part of the Numbers app, which this computer does not have")
    content = json.loads(file.read_text("utf-8"))
    titles = {str(group["id"]): _title(group["localizationKey"]) for group in content["categories"]}
    found: dict[str, LibraryShape] = {}
    for entry in _ordered(content):
        name = title = _title(entry["localizationKey"])
        number = 2
        while name in found:
            name, number = f"{title} {number}", number + 1
        groups = tuple(titles[i] for i in entry["categories"] if i in titles)
        found[name] = LibraryShape(name, groups, entry["shapePath"], entry["localizationKey"])
    return found


def _ordered(content: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Yield the shapes in the order in which the app shows them."""
    seen = set()
    for group in content["categories"]:
        for identifier in group["shapeIDs"]:
            if identifier not in seen:
                seen.add(identifier)
                yield content["shapesByID"][str(identifier)]


def _title(key: str) -> str:
    return re.sub(r"_\d+$", "", key)


def library_outline(name: str) -> tuple[Any, float, float]:
    """Return the path source, width and height of a shape in the library."""
    shapes = library()
    if name not in shapes:
        words = name.casefold().split()
        near = [known for known in shapes if any(word in known.casefold() for word in words)][:8]
        hint = f"; did you mean {', '.join(near)}?" if near else ""
        raise ValueError(f"the shape library has no {name!r}{hint}")
    source, width, height = paths.from_svg(shapes[name].svg)
    source.name = shapes[name].key
    return source, width, height
