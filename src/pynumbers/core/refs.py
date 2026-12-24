"""Find the object and data references inside a message.

Object headers list every object that a payload points to. We derive those lists
from the message itself, so model code never has to keep them in step by hand.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from dataclasses import field as dc_field
from functools import cache
from typing import Any

from .schema import message_class

_REFERENCE, _DATA = "ObjectLink", "FileLink"


@cache
def _can_hold_reference(name: str) -> bool:
    """Tell whether a message type can contain a reference at any depth."""
    seen, todo = {name}, [name]
    while todo:
        descriptor = message_class(todo.pop()).DESCRIPTOR
        for field in descriptor.fields:
            child = field.message_type
            if child is None:
                continue
            if child.name in (_REFERENCE, _DATA):
                return True
            if child.name not in seen:
                seen.add(child.name)
                todo.append(child.name)
    return False


# Back references. The app lists these as weak links between components, and it
# leaves them out of the object header. Derived from the documents that ship with
# Numbers 16; ``tests/test_core.py`` checks the rule against them.
WEAK_FIELDS = frozenset(
    {
        "Record12028.sheet",
        "FormulaHolder.object",
        "Chart.preset",
        "Record3045.field_1",
        "Connector.first",
        "Connector.second",
        "PlacedObject.parent",
        "Record3061.field_2",
        "ObjectContainer.objects",
        "StyleInfo.style_register",
        "StyleChildren.children",
        "StyleChildren.parent",
        "StyleRegister.styles",
        "TemplateStyles.style_register",
        "RowOrder.table",
        "TableSelection.table",
        "GroupRowFormats.table",
        "GroupRows.table",
        "Table.preset",
        "Text.style_register",
    }
)


def walk(message: Any) -> Iterator[tuple[Any, Any]]:
    """Yield ``(field descriptor, reference message)`` for every reference in ``message``."""
    if not _can_hold_reference(message.DESCRIPTOR.name):
        return
    stack = [message]
    while stack:
        for field, value in stack.pop().ListFields():
            child = field.message_type
            if child is None:
                continue
            name = child.name
            items = value if field.is_repeated else (value,)
            if name in (_REFERENCE, _DATA):
                for item in items:
                    yield field, item
            elif _can_hold_reference(name):
                stack.extend(items)


@dataclass(slots=True)
class References:
    """Identifiers that one message points to."""

    strong: set[int] = dc_field(default_factory=set)
    weak: set[int] = dc_field(default_factory=set)
    data: Counter[int] = dc_field(default_factory=Counter)


def collect(message: Any) -> References:
    found = References()
    for field, ref in walk(message):
        if not ref.id:
            continue
        if field.message_type.name == _DATA:
            found.data[ref.id] += 1
        elif f"{field.containing_type.name}.{field.name}" in WEAK_FIELDS:
            found.weak.add(ref.id)
        else:
            found.strong.add(ref.id)
    found.weak -= found.strong
    return found


def remap(message: Any, object_ids: Mapping[int, int]) -> None:
    """Rewrite object references in place. Identifiers that are not in the map stay."""
    for field, ref in walk(message):
        if field.message_type.name == _REFERENCE:
            ref.id = object_ids.get(ref.id, ref.id)
