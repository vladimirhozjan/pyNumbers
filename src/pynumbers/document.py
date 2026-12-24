"""Document: open, create and save Numbers files."""

from __future__ import annotations

import os
import plistlib
import uuid
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, BinaryIO

from .calculation import Market, Rates, Stocks
from .charts.chart import Chart
from .context import FORM, Context
from .copying import copy_object, free_name
from .core.locales import is_known
from .core.package import read_package, write_package
from .core.schema import new
from .core.store import DOCUMENT_ID, ObjectStore
from .formats import CustomFormat
from .forms import Form
from .seed import blank_bytes, seed_store, shared_styles
from .sheet import Sheet
from .styles import CHARACTER_STYLE, TEXT_STYLE, Style
from .tables.categories import group_owner, is_grouped
from .tables.cells import Cell
from .tables.header_names import write_header_names
from .tables.results import calculate
from .tables.table import Table

_PROPERTIES = "Metadata/Properties.plist"
_OTHER_KINDS = {".xlsx", ".xls", ".csv", ".tsv", ".pdf", ".ods", ".json", ".txt"}
_IDENTIFIER = "Metadata/DocumentIdentifier"
# Paper sizes in points, portrait.
PAPERS = {
    "a3": ("iso-a3", 842, 1191),
    "a4": ("iso-a4", 595, 842),
    "a5": ("iso-a5", 420, 595),
    "b5": ("iso-b5", 499, 709),
    "letter": ("na-letter", 612, 792),
    "legal": ("na-legal", 612, 1008),
    "tabloid": ("tabloid", 792, 1224),
}


class Sheets(Sequence[Sheet]):
    """The sheets of a document: ``doc.sheets[0]``, ``doc.sheets["Costs"]``, ``doc.sheets.add("Costs")``."""

    __slots__ = ("_context", "_document")

    def __init__(self, document: Document) -> None:
        self._document = document
        self._context = document._context

    def _items(self) -> list[Sheet]:
        return [self._wrap(identifier) for identifier in self._context.sheet_ids()]

    def _wrap(self, identifier: int) -> Sheet:
        is_form = self._context.store.type_name(identifier) == FORM
        return (Form if is_form else Sheet)(self._document, identifier)

    def __len__(self) -> int:
        return len(self._context.root.sheets)

    def __iter__(self) -> Iterator[Sheet]:
        return iter(self._items())

    def __getitem__(self, key: int | str) -> Sheet:  # type: ignore[override]
        items = self._items()
        if isinstance(key, (int, slice)):
            return items[key]
        for sheet in items:
            if sheet.name == key:
                return sheet
        raise KeyError(f"no sheet named {key!r}; the document has {', '.join(repr(s.name) for s in items)}")

    def __contains__(self, key: object) -> bool:
        return any(key in (sheet, sheet.name) for sheet in self._items())

    def add(self, name: str | None = None, *, at: int | None = None) -> Sheet:
        """Add an empty sheet at the end, or before position ``at``."""
        if name is None:
            number = len(self) + 1
            while f"Sheet {number}" in self:
                number += 1
            name = f"Sheet {number}"
        if name in self:
            raise ValueError(f"the document already has a sheet named {name!r}")
        source, store = seed_store(), self._context.store
        root = source.find("Sheet")[0]
        known = shared_styles(self._context, source)
        content = {r.id for r in source[root].objects}
        mapping = store.copy_graph(root, source=source, shared=lambda i, kind: 0 if i in content else known(i, kind))
        identifier = mapping[root]
        record = store.edit(identifier)
        record.name = name
        del record.objects[:]
        order = self._context.sheet_ids()
        order.insert(len(order) if at is None else at, identifier)
        self._document._set_sheets(order)
        self._document._outline_add(None, identifier)
        return Sheet(self._document, identifier)

    def add_form(self, table: Table, name: str | None = None) -> Form:
        """Add a form for a table, right after the sheet of the table. iPhone and iPad show it."""
        if name is None:
            name = f"{table.name} Form"
            name = free_name(name, self) if name in self else name
        Form._check(table)
        sheet, store = self.add(name, at=self._context.sheet_ids().index(table.sheet._id) + 1), self._context.store
        identifier = store.add(new(FORM, sheet=sheet._record)).id
        order = [identifier if i == sheet._id else i for i in self._context.sheet_ids()]
        self._document._outline_remove(sheet._id)
        self._document._set_sheets(order)
        self._document._outline_add(None, identifier)
        store.drop(sheet._id)
        form = Form(self._document, identifier)
        form.table = table
        return form

    def duplicate(self, sheet: Sheet, name: str | None = None) -> Sheet:
        """Copy a sheet with everything on it. The copy stands right after it.

        Formulas and charts that read tables of the sheet read those of the copy.
        """
        if name is None:
            name = free_name(sheet.name, self)
        elif name in self:
            raise ValueError(f"the document already has a sheet named {name!r}")
        identifier = copy_object(self._context, sheet._id)[sheet._id]
        made = self._wrap(identifier)
        made._edit().name = name
        order = self._context.sheet_ids()
        order.insert(order.index(sheet._id) + 1, identifier)
        self._document._set_sheets(order)
        self._document._outline_add(None, identifier)
        for item in made.objects:
            if isinstance(item, (Table, Chart)):
                self._document._outline_add(identifier, item._id)
        for table in made.tables:
            if table.pivot and table.pivot.has_fields:
                table.pivot.refresh()
        return made

    def move(self, sheet: Sheet, to: int) -> None:
        """Move a sheet so that it ends up at position ``to``."""
        order = [i for i in self._context.sheet_ids() if i != sheet._id]
        order.insert(to, sheet._id)
        self._document._set_sheets(order)

    def remove(self, sheet: Sheet) -> None:
        if len(self) == 1:
            raise ValueError("a document needs at least one sheet")
        for item in sheet.objects:
            item.delete()
        self._document._outline_remove(sheet._id)
        self._document._set_sheets([i for i in self._context.sheet_ids() if i != sheet._id])
        self._context.store.drop(sheet._id)

    def __repr__(self) -> str:
        return repr(self._items())


class Document:
    """A Numbers document.

    >>> doc = Document()
    >>> table = doc.sheets[0].tables.add("Costs", [["Item", "Price"], ["Paper", 12.5]])
    >>> doc.save("costs.numbers")

    ``Document("costs.numbers")`` opens a file. ``Document()`` starts a new one with an empty sheet.
    """

    __slots__ = ("_context", "_password", "_store", "path")

    def __init__(
        self,
        source: str | os.PathLike[str] | bytes | BinaryIO | None = None,
        *,
        password: str | None = None,
    ) -> None:
        self.path = Path(source) if isinstance(source, (str, os.PathLike)) else None
        files = read_package(blank_bytes() if source is None else source, password=password)
        self._context = Context(ObjectStore(files))
        self._store = self._context.store
        self._password = password
        if source is None:
            self._start_empty()

    def _start_empty(self) -> None:
        self._store.files = {n: d for n, d in self._store.files.items() if not n.startswith("preview")}
        identity = str(uuid.uuid4()).upper()
        self._store.files[_IDENTIFIER] = identity.encode()
        properties = plistlib.loads(self._store.files[_PROPERTIES])
        properties |= dict.fromkeys(("documentUUID", "stableDocumentUUID", "shareUUID"), identity)
        properties["privateUUID"] = str(uuid.uuid4()).upper()
        self._store.files[_PROPERTIES] = plistlib.dumps(properties, fmt=plistlib.FMT_BINARY)
        self.locale = "en_US"
        for table in list(self.sheets[0].tables):
            table.delete()

    # -- content ----------------------------------------------------------------

    @property
    def sheets(self) -> Sheets:
        return Sheets(self)

    @property
    def custom_formats(self) -> list[CustomFormat]:
        """Custom data formats stored in the document."""
        return self._context.custom_formats

    @property
    def text_styles(self) -> dict[str, Style]:
        """Named paragraph styles, such as ``Title`` and ``Body``."""
        return self._styles(TEXT_STYLE)

    @property
    def character_styles(self) -> dict[str, Style]:
        return self._styles(CHARACTER_STYLE)

    def _styles(self, kind: str) -> dict[str, Style]:
        sheet = self._context.styles
        return {name: Style(**sheet.values(i)) for name, i in sheet.names(kind).items()}

    def add_text_style(self, name: str, *, based_on: str = "Body", **parts: Any) -> None:
        """Add a named paragraph style: ``doc.add_text_style("Warning", color="red", bold=True)``."""
        sheet = self._context.styles
        sheet.add_named(TEXT_STYLE, name, sheet.named(TEXT_STYLE, based_on), dict(Style.of(parts).items()))

    def add_character_style(self, name: str, **parts: Any) -> None:
        sheet = self._context.styles
        base = sheet.by_identifier("character-style-null") or 0
        sheet.add_named(CHARACTER_STYLE, name, base, dict(Style.of(parts).items()))

    def change_text_style(self, name: str, **parts: Any) -> None:
        """Change a named paragraph style and with it all text that uses it."""
        sheet = self._context.styles
        sheet.change(sheet.named(TEXT_STYLE, name), dict(Style.of(parts).items()))

    def _table_of(self, uid: tuple[int, int]) -> Table | None:
        """Return the table that formulas know by a UUID."""
        for sheet in self.sheets:
            for table in sheet.tables:
                if table._data.uid == uid:
                    return table
        return None

    # -- settings ---------------------------------------------------------------

    @property
    def locale(self) -> str:
        """Language and region that numbers and dates follow, such as ``sl_SI``."""
        return self._context.root.settings.language_settings.locale

    @locale.setter
    def locale(self, identifier: str) -> None:
        if not is_known(identifier):
            raise ValueError(f"not a language and region: {identifier!r}. Use codes such as 'sl_SI', 'en_GB' or 'de'")
        settings = self._store.edit(DOCUMENT_ID).settings.language_settings
        settings.locale = identifier
        settings.field_12 = 1
        settings.ClearField("names")

    @property
    def paper(self) -> str:
        """Paper for print: a3, a4, a5, b5, letter, legal or tabloid."""
        identifier = self._context.root.paper_name
        return next((name for name, (code, _, _) in PAPERS.items() if code == identifier), identifier)

    @paper.setter
    def paper(self, name: str) -> None:
        if name.lower() not in PAPERS:
            raise ValueError(f"paper must be one of {', '.join(PAPERS)}")
        code, width, height = PAPERS[name.lower()]
        root = self._store.edit(DOCUMENT_ID)
        root.paper_name = code
        root.paper_size.width, root.paper_size.height = width, height

    @property
    def template(self) -> str | None:
        """Name of the template that the document was made from."""
        return self._context.root.settings.template_name or None

    # -- calculation ------------------------------------------------------------

    def calculate(self, *, stocks: Stocks | None = None, rates: Rates | None = None) -> list[Cell]:
        """Calculate all formulas here, without the app, so that ``cell.value`` gives their results.

        The app calculates again when it opens the document. Returned are the cells that only
        the app can calculate, such as stock prices; they keep the value that they had.

        The app gets prices and rates from its service. Here you give them, the ones of now
        or a function that finds them, also for a day in the past:

        >>> doc.calculate(stocks={"AAPL": 342.43}, rates={("USD", "EUR"): 0.9366})
        >>> doc.calculate(stocks=lambda symbol, day: my_prices[symbol, day])

        In place of a price, more facts work too: ``{"price": 342.43, "name": "Apple Inc."}``.
        """
        market = Market(stocks, rates)
        tables = {table._data.uid: table for sheet in self.sheets for table in sheet.tables}
        return [tables[uid][row, column] for uid, row, column, _ in calculate(self._context, market)]

    # -- save -------------------------------------------------------------------

    def save(
        self,
        target: str | os.PathLike[str] | BinaryIO | None = None,
        *,
        password: str | None = None,
        password_hint: str = "",
    ) -> None:
        """Write the document. Without ``target`` it goes back to the file it came from.

        ``password`` encrypts it. A document opened with a password keeps that password;
        ``password=""`` removes it.
        """
        target = target if target is not None else self.path
        if target is None:
            raise ValueError("give a file name: this document has none yet")
        if isinstance(target, (str, os.PathLike)) and Path(target).suffix.lower() in _OTHER_KINDS:
            raise ValueError(
                f"save() writes Numbers documents, not {Path(target).suffix}. On a Mac, pynumbers.app.export() "
                "makes PDF, Excel and CSV files of a saved document"
            )
        if password is not None:
            self._password = password or None
        write_package(target, self._files(), password=self._password, hint=password_hint)
        if isinstance(target, (str, os.PathLike)):
            self.path = Path(target)

    def to_bytes(self) -> bytes:
        """Return the document as the content of a ``.numbers`` file."""
        import io

        stream = io.BytesIO()
        write_package(stream, self._files(), password=self._password)
        return stream.getvalue()

    def _flush_tables(self) -> set[Any]:
        """Store all changes of tables. Return the tables whose values may need calculation."""
        names = self._context.names
        grouped = [data for data in names.opened() if is_grouped(data)]
        changed = {data.uid: group_owner(data) for data in grouped if data.flush()}
        for data in names.tables() if changed else ():
            # The graph shows formulas where the groups are now.
            data.formulas_changed |= data.refers_to_groups(set(changed.values()))
        return changed.keys() | {data.uid for data in names.opened() if data.flush()}

    def _files(self) -> dict[str, bytes]:
        changed = self._flush_tables()
        if changed:
            self._context.refresh_charts(changed)
            write_header_names(self._context)
            self._context.engine.request_calculation()
        files = self._store.to_files()
        properties = plistlib.loads(files[_PROPERTIES]) if _PROPERTIES in files else {}
        identity = files.get(_IDENTIFIER, b"").decode() or str(uuid.uuid4()).upper()
        version = str(uuid.uuid4()).upper()
        for key in ("documentUUID", "shareUUID", "stableDocumentUUID"):
            properties[key] = identity
        properties |= {"versionUUID": version, "revision": f"0::{version}"}
        files[_PROPERTIES] = plistlib.dumps(properties, fmt=plistlib.FMT_BINARY)
        files[_IDENTIFIER] = identity.encode()
        # The old preview pictures no longer show what is inside.
        return {name: data for name, data in files.items() if not name.startswith("preview")}

    # -- structure ----------------------------------------------------------------

    def _set_sheets(self, order: list[int]) -> None:
        root = self._store.edit(DOCUMENT_ID)
        del root.sheets[:]
        for identifier in order:
            root.sheets.add(id=identifier)
        tree = self._context.root.outline.id
        if tree in self._store:
            nodes = {self._store[r].object.id: r.id for r in self._store[tree].children}
            record = self._store.edit(tree)
            del record.children[:]
            for identifier in order:
                if identifier in nodes:
                    record.children.add(id=nodes[identifier])
        self._context.names.forget()

    def _outline_node(self, target: int) -> tuple[int, int] | None:
        """Return the (node, parent node) of an object in the sidebar tree."""
        todo = [self._context.root.outline.id]
        while todo:
            parent = todo.pop()
            if parent not in self._store:
                continue
            for child in self._store[parent].children:
                if self._store[child].object.id == target:
                    return child.id, parent
                todo.append(child.id)
        return None

    def _outline_add(self, sheet: int | None, target: int) -> None:
        """List a sheet, or an object of a sheet, in the sidebar."""
        root = self._context.root.outline.id
        found = self._outline_node(sheet) if sheet is not None else (root, 0)
        if found is None:
            return
        node = self._store.add(new("OutlineItem", object={"id": target}), near=DOCUMENT_ID)
        self._store.edit(found[0]).children.add().CopyFrom(node)
        if sheet is None:
            self._set_sheets(self._context.sheet_ids())

    def _outline_remove(self, target: int) -> None:
        found = self._outline_node(target)
        if found is None:
            return
        node, parent = found
        record = self._store.edit(parent)
        kept = [r.id for r in record.children if r.id != node]
        del record.children[:]
        for identifier in kept:
            record.children.add(id=identifier)
        self._store.drop(node)

    def __repr__(self) -> str:
        return f"<Document {self.path.name if self.path else 'new'!r}: {len(self.sheets)} sheets>"
