"""The bundled blank document: the start of every new document, table and sheet."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from functools import lru_cache
from importlib.resources import files
from typing import Any

from .context import Context
from .core.package import read_package
from .core.schema import new
from .core.store import ObjectStore, new_uuid
from .engine import OWNER_SPAN, PIVOT_SOURCE_KIND, WATCHER_KIND
from .formula.names import Uid
from .formula.parser import cf_uuid
from .formula.render import uid_of
from .styles import style_head


@lru_cache(maxsize=1)
def blank_bytes() -> bytes:
    return (files(__package__) / "data" / "blank.numbers").read_bytes()


@lru_cache(maxsize=1)
def seed_store() -> ObjectStore:
    """Return the blank document for copying from. Never change it."""
    return ObjectStore(read_package(blank_bytes()))


def shared_styles(context: Context, source: ObjectStore) -> Callable[[int, str], int | None]:
    """Say which object of this document takes the place of a style of ``source``."""
    styles = context.styles

    def find(identifier: int, type_name: str) -> int | None:
        if type_name == "StyleRegister":
            return styles.identifier
        if type_name == "TemplateStylesRecord":
            return context.root.template_styles.id
        if type_name.endswith("Style"):
            head = style_head(source[identifier])
            return styles.by_identifier(head.key) if head.key else None
        return None

    return find


def new_table(context: Context, sheet: int, name: str, *, pivot: Uid | None = None) -> int:
    """Create an empty table object for a sheet and return its identifier.

    With ``pivot`` it becomes the copy of the source that a pivot table keeps.
    """
    source, store = seed_store(), context.store
    root = source.find("TableObject")[0]
    known = shared_styles(context, source)
    model_id = source[root].table.id
    skipped = _style_references(source[model_id])

    shared_ids: set[int] = set()

    def shared(identifier: int, type_name: str) -> int | None:
        # The preset gives the table its styles below. Until then nothing of them is copied.
        if identifier in skipped or type_name in ("Sheet", "TablePresetHolder"):
            return 0
        target = known(identifier, type_name)
        if target is not None:
            shared_ids.add(target)
        return target

    # The app looks for tables next to the calculation engine, not next to the sheet.
    mapping = store.copy_graph(root, source=source, shared=shared, near=context.engine.identifier)
    info = store.edit(mapping[root])
    info.placement.parent.id = sheet
    model = store.edit(mapping[model_id])
    base = new_uuid()
    if pivot is not None:
        base.low, base.high = pivot[0] + PIVOT_SOURCE_KIND, pivot[1]
    old = source[model_id].field_84.uuid
    made = [target for origin, target in mapping.items() if target in store and origin in source and target]
    rebase_uuids(store, set(made) - shared_ids, {(old.low - WATCHER_KIND, old.high): (base.low, base.high)})
    # The app finds a table's formulas by this text: it must spell the same UUID.
    text = uuid.UUID(bytes=base.low.to_bytes(8, "little") + base.high.to_bytes(8, "little"))
    model.uuid = str(text).upper()
    context.apply_table_preset(model, 0)
    model.name = name
    model.header_row_count = model.header_column_count = 0
    info.placement.title_hidden = info.placement.caption_hidden = True
    if pivot is None:
        context.engine.add_table((base.low, base.high), mapping[root])
    else:
        context.engine.add_pivot_source((base.low, base.high), pivot)
    return mapping[root]


def _style_references(model: Any) -> set[int]:
    return {
        value.id
        for field, value in model.ListFields()
        if field.message_type is not None and field.message_type.name == "ObjectLink" and "style" in field.name
    }


def rebase_uuids(store: ObjectStore, identifiers: Iterable[int], bases: dict[Uid, Uid]) -> None:
    """Give copied objects a new identity.

    All formula owners of a table have the table's UUID plus a small number. So every
    UUID close to an old one becomes the new one plus the same number. ``bases`` maps old
    table UUIDs to new ones.
    """

    def moved(lower: int, upper: int) -> Uid | None:
        for (start, high), target in bases.items():
            if upper == high and 0 <= lower - start < OWNER_SPAN:
                return target[0] + lower - start, target[1]
        return None

    def visit(message: Any) -> None:
        for field, value in message.ListFields():
            if field.message_type is None:
                continue
            name = field.message_type.name
            for item in value if field.is_repeated else (value,):
                if name == "Uuid":
                    uid = moved(item.low, item.high)
                    if uid:
                        item.low, item.high = uid
                elif name == "UuidWords":
                    uid = moved(*uid_of(item))
                    if uid:
                        item.CopyFrom(new(name, **cf_uuid(uid)))
                elif name != "ObjectLink":
                    visit(item)

    for identifier in identifiers:
        visit(store.edit(identifier))
