"""Lists the words of all headers, by which INDIRECT and REFERENCE.NAME know cells in the app."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..core.locales import speaking
from ..core.schema import new
from ..display import show
from ..formula.functions import FUNCTION_IDS
from ..formula.references import functions_used
from ..values import CellError
from .grouping import key

if TYPE_CHECKING:
    from ..context import Context
    from .data import TableData

_ASKS = {FUNCTION_IDS["INDIRECT"], FUNCTION_IDS["REFERENCE.NAME"]}


def write_header_names(context: Context) -> None:
    """Write the list again. What it held before keeps its place in the graph."""
    store = context.store
    home = store[context.engine.identifier].header_names.id
    if home not in store:
        return
    listed = store.edit(home)
    tables = [data for data in context.names.tables() if not data.is_locked]
    page = store.edit(listed.page) if listed.HasField("page") else None
    if page is None and not any(functions_used(record) & _ASKS for data in tables for _, _, record in data.formulas()):
        return
    numbers: dict[Any, int] = {key(table.table_uuid): table.cell.column for table in listed.tables}
    numbers |= {entry.name: entry.cell.column for entry in page.names} if page else {}
    following = max(numbers.values(), default=0)

    def place(name: Any) -> dict[str, int]:
        nonlocal following
        if name not in numbers:
            following += 1
            numbers[name] = following
        return {"column": numbers[name], "row": 1}

    del listed.tables[:]
    found: dict[str, dict[Any, dict[Any, list[Any]]]] = {}
    for data in tables:
        rows, columns = data.line_uids(0), data.line_uids(1)
        model = data.model
        if not (model.header_row_count or model.header_column_count):
            continue
        listed.tables.add(
            table_uuid=_uuid(data.uid),
            cell=place(data.uid),
            header_row_uuids=rows[: model.header_row_count],
            header_column_uuids=columns[: model.header_column_count],
        )
        top = [(r, c) for r in range(model.header_row_count) for c in range(data.columns)]
        side = [(r, c) for c in range(model.header_column_count) for r in range(model.header_row_count, data.rows)]
        for row, column in [*top, *side]:
            for word in dict.fromkeys(_shown(data, row, column).casefold().replace("’", " ").split()):
                found.setdefault(word, {}).setdefault(data.uid, {}).setdefault(column, []).append(rows[row])
    if not found:  # The app does not open a document with an empty list.
        if page is not None:
            old = listed.page.id
            listed.ClearField("page")
            store.drop(old)
        return
    if page is None:
        reference = store.add(new("HeaderNamePage"), near=home)
        listed = store.edit(home)
        listed.page.CopyFrom(reference)
        page = store.edit(reference)
    del page.names[:]
    uids = {data.uid: data.line_uids(1) for data in tables}
    for text, homes in sorted(found.items()):
        entry = page.names.add(name=text, cell=place(text))
        for uid, columns in homes.items():
            table = entry.places.tables.add(table_uuid=_uuid(uid))
            for column, rows in columns.items():
                table.columns.columns.add(column_uuid=uids[uid][column], row_uuids=rows)
    page.first_name, page.last_name = min(found), max(found)


def _shown(data: TableData, row: int, column: int) -> str:
    value = data.value(row, column)
    if value is None or isinstance(value, CellError):
        return ""
    if isinstance(value, str):
        return value
    with speaking(data.context.locale):
        return show(value, data.shown_format(row, column))


def _uuid(uid: tuple[int, int]) -> Any:
    return new("Uuid", low=uid[0], high=uid[1])
