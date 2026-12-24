"""Copies of sheets and objects inside one document."""

from __future__ import annotations

import uuid
from collections.abc import Container
from typing import TYPE_CHECKING

from .charts.data import uid_of, write_graph
from .core.store import new_uuid
from .formula.names import Uid
from .seed import rebase_uuids
from .styles import style_head

if TYPE_CHECKING:
    from .context import Context

_TABLE, _CHART = "TableObject", "ChartObject"
# These belong to the document. A copy uses the same ones.
_COMMON = frozenset(
    {
        "Document",
        "TemplateStylesRecord",
        "Calculation",
        "ChartPreset",
        "Author",
        "StyleRegister",
        "TablePresetHolder",
    }
)


def copy_object(context: Context, root: int) -> dict[int, int]:
    """Copy an object with all it owns. References inside it lead to the copies.

    Returns old identifier → new identifier. The caller puts the copy in its place.
    """
    store, names = context.store, context.names
    for data in names.opened():
        # The copy starts from the stored form. What waits to be calculated still waits.
        data.values_changed = data.flush()

    def shared(identifier: int, type_name: str) -> int | None:
        if type_name in _COMMON:
            return identifier
        if not type_name.endswith("Style"):
            return None
        # Setting the look of an object changes its own variation of a style, so a copy needs another.
        return context.styles.new_variation(identifier) if style_head(store[identifier]).is_child else identifier

    mapping = store.copy_graph(root, shared=shared)
    made = {old: copy for old, copy in mapping.items() if copy not in mapping and copy in store}

    bases: dict[Uid, Uid] = {}
    tables, charts = [], []
    for old, copy in made.items():
        kind = store.type_name(copy)
        if kind == _TABLE:
            base = new_uuid()
            bases[names.data_of(old).uid] = base.low, base.high
            tables.append((copy, (base.low, base.high)))
        elif kind == _CHART:
            charts.append(copy)
    fresh = [copy for copy in made.values() if not store.type_name(copy).endswith("Style")]
    rebase_uuids(store, fresh, bases)
    for copy, uid in tables:
        text = uuid.UUID(bytes=uid[0].to_bytes(8, "little") + uid[1].to_bytes(8, "little"))
        store.edit(store[copy].table).uuid = str(text).upper()
        context.engine.add_table(uid, copy)
        data = names.data_of(copy)
        if data.merges:
            data.write_merges()
        data.formulas_changed = data.values_changed = data.highlighting_changed = data.filters_changed = True
    for copy in charts:
        reference = store[copy].chart.formulas
        if reference.id in store:
            record = store.edit(reference)
            record.uuid = str(uuid.uuid4()).upper()
            context.engine.add_chart(uid_of(record.uuid), reference.id)
            write_graph(context, record)
    return mapping


def free_name(name: str, taken: Container[str]) -> str:
    """Return the name that the app would give to a copy."""
    number = 1
    while f"{name}-{number}" in taken:
        number += 1
    return f"{name}-{number}"
