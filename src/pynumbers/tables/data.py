"""Content of one table: cells, shared lists, sizes and hidden lines. Internal to the package."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterable, Iterator, Sequence
from decimal import Decimal
from functools import cached_property
from typing import TYPE_CHECKING, Any

from ..coordinates import Area
from ..core import decimal128
from ..core.schema import new
from ..core.store import new_uuid
from ..errors import FormulaError, UnsupportedError
from ..formats import (
    POPUP,
    RATING,
    SLIDER,
    STEPPER,
    Date,
    Duration,
    Format,
    PopUp,
    Rating,
    Slider,
    Stepper,
    control_record,
    menu_items,
    menu_record,
)
from ..formula import parse, render
from ..formula.names import Uid
from ..formula.parser import area_formula, cf_uuid, spilled_formula
from ..formula.references import follow, group_references, spill_owner
from ..text import RichText
from ..values import CellError, from_seconds, to_seconds
from . import cellcodec as codec
from .borders import Borders
from .categories import group_owner, is_grouped, write_groups
from .cellcodec import CellData
from .datalist import DataList
from .filters import filter_formulas
from .grid import Grid
from .grouping import key, write_uids

if TYPE_CHECKING:
    from ..context import Context

# List name → (field of the data store, field of the list entry).
_LISTS = {
    "string": ("texts", "text"),
    "style": ("styles", "object"),
    "formula": ("formulas", "formula"),
    "rich_text": ("rich_texts", "rich_text"),
    "highlighting": ("highlight_rules", "object"),
    "comment": ("comments", "comment"),
    "control": ("controls", "control"),
    "format": ("number_formats", "format"),
    "import_warning": ("field_20", "field_16"),
}
# Cell field → list that it points into.
_CELL_LISTS = {
    "string": "string",
    "rich_text": "rich_text",
    "cell_style": "style",
    "text_style": "style",
    "highlighting": "highlighting",
    "formula": "formula",
    "control": "control",
    "comment": "comment",
    "import_warning": "import_warning",
    **dict.fromkeys(codec.FORMAT_SLOTS, "format"),
}
_CONTENT = ("string", "rich_text", "formula", "import_warning")
_OWNED = ("rich_text", "comment")  # Entries that belong to one cell each.
_NUMERIC_KINDS = (codec.NUMBER, codec.CURRENCY)
_FORMULA_LIST_FLAG, _STRING_FLAG = 0x200, 0x8

Value = None | bool | int | float | str | dt.datetime | dt.timedelta | CellError
Input = Value | Decimal | dt.date | RichText


Place = tuple[int, int]
SLOT_OF_KIND = {kind: slot for slot, kind in codec.FORMAT_SLOTS.items()}


class TableData:
    """``model`` is given for a table model that has no table object: the source copy of a pivot table."""

    def __init__(self, context: Context, info: int, model: int | None = None) -> None:
        self.context = context
        self.store = context.store
        self.info = info
        self.identifier = model or self.store[info].table.id
        # The content of a pivot table comes from its source, so nothing else may change it.
        self.is_locked = model is None and self.store[info].is_pivot
        self._lists: dict[str, DataList] = {}
        self._orphans: set[int] = set()
        self._hidden: dict[int, set[int]] = {}
        self._errors: dict[Place, str] | None = None
        self._spills: dict[Place, list[Place]] | None = None
        self.formulas_changed = False
        self.values_changed = False
        self.changed = False
        self.highlighting_changed = False
        self.filters_changed = False

    @property
    def model(self) -> Any:
        """The ``Table``, for reading."""
        return self.store[self.identifier]

    def edit_model(self) -> Any:
        return self.store.edit(self.identifier)

    @cached_property
    def uid(self) -> tuple[int, int]:
        """The UUID that formulas use for this table."""
        owner = self.model.field_84.uuid
        return owner.low - 35, owner.high

    @cached_property
    def grid(self) -> Grid:
        return Grid(self.store, self.model.data)

    @cached_property
    def borders(self) -> Borders:
        reference = self.model.borders
        if not reference.id and is_grouped(self):
            return Borders(self.context, None)
        if not reference.id:
            home = new("Borders", change_count=0, column_count=self.columns, row_count=self.rows)
            reference = self.store.add(home, near=self.identifier)
            self.edit_model().borders.CopyFrom(reference)
        return Borders(self.context, reference.id)

    def drop_borders(self) -> None:
        self.borders.drop()
        self.edit_model().ClearField("borders")
        self.__dict__.pop("borders")

    def list(self, name: str) -> DataList:
        found = self._lists.get(name)
        if found is None:
            field, entry = _LISTS[name]
            found = DataList(self.store, getattr(self.model.data, field).id, entry)
            self._lists[name] = found
        return found

    @property
    def rows(self) -> int:
        return self.model.row_count

    @property
    def columns(self) -> int:
        return self.model.column_count

    def _check_unlocked(self) -> None:
        if self.is_locked:
            raise UnsupportedError("a pivot table takes its content from its source: use table.pivot to change it")

    # -- values ---------------------------------------------------------------

    def value(self, row: int, column: int) -> Value:
        """Return the value of a cell without decoding more of it than needed."""
        cell = self.grid.get(row, column)
        if cell is None:
            return None
        if type(cell) is not bytes:
            if cell.kind == codec.ERROR:  # type: ignore[union-attr]
                return CellError(self.errors.get((row, column), ""))
            return self._decoded_value(cell)  # type: ignore[arg-type]
        kind = cell[1]
        if kind in _NUMERIC_KINDS:
            return codec.raw_number(cell)
        if kind == codec.TEXT:
            return self.list("string")[codec.raw_field(cell, _STRING_FLAG)]  # type: ignore[index]
        if kind == codec.EMPTY:
            return None
        if kind == codec.ERROR:
            return CellError(self.errors.get((row, column), ""))
        return self._decoded_value(CellData.unpack(cell))

    def _decoded_value(self, cell: CellData) -> Value:
        kind = cell.kind
        if kind in _NUMERIC_KINDS:
            return decimal128.unpack(cell.decimal) if cell.decimal is not None else cell.double
        if kind == codec.TEXT:
            return self.list("string").get(cell.string, "")
        if kind == codec.RICH_TEXT:
            return self.context.text.plain(self._text_storage(cell))
        if kind == codec.DATE:
            try:
                return from_seconds(cell.seconds)
            except OverflowError:
                return CellError("Python has no dates before year 1 or after year 9999")
        if kind == codec.BOOLEAN:
            return bool(cell.double)
        if kind == codec.DURATION:
            return dt.timedelta(seconds=cell.double)
        if kind == codec.ERROR:
            return CellError()
        return None

    def _text_storage(self, cell: CellData) -> int:
        return self.store[self.list("rich_text")[cell.rich_text]].text.id

    def rich_text(self, row: int, column: int) -> RichText:
        cell = self.grid.read(row, column)
        if cell is not None and cell.kind == codec.RICH_TEXT:
            return self.context.text.read(self._text_storage(cell))
        value = self.value(row, column)
        return RichText("" if value is None else str(value))

    def set_value(self, row: int, column: int, value: Input) -> None:
        """Set a value. The formats, style and comment of the cell stay."""
        self._check_unlocked()
        if value is None and self.grid.get(row, column) is None:
            return
        cell = self.grid.edit(row, column)
        if cell.formula is not None and (row, column) in self.spills:
            self._drop_spill((row, column))
        self._release_content(cell)
        self.values_changed = True
        cell.kind, cell.decimal, cell.double, cell.seconds = codec.EMPTY, None, None, None
        cell.formula_error = None
        if value is None:
            if cell.is_blank:
                self.grid.put(row, column, None)
        elif isinstance(value, str):
            if value.startswith("=") and len(value) > 1:
                self._set_formula(cell, row, column, value)
                return
            self._set_plain(cell, value)
        elif isinstance(value, RichText):
            self._set_rich_text(cell, row, column, value)
        else:
            self._set_plain(cell, value)

    def _set_plain(self, cell: CellData, value: Any) -> None:
        if isinstance(value, str):
            cell.kind = codec.TEXT
            cell.string = self.list("string").acquire(value)
        elif isinstance(value, bool):
            cell.kind, cell.double = codec.BOOLEAN, float(value)
            self._show(cell, "boolean_format")
        elif isinstance(value, (int, float, Decimal)):
            cell.decimal = decimal128.pack(value)
            is_money = cell.format_kind == codec.FORMAT_SLOTS["currency_format"]
            cell.kind = codec.CURRENCY if is_money else codec.NUMBER
            if not is_money:
                self._show(cell, "number_format")
        elif isinstance(value, dt.date):
            cell.kind, cell.seconds = codec.DATE, to_seconds(value)
            if cell.date_format is None:
                timed = isinstance(value, dt.datetime) and value.time() != dt.time()
                self._add_format(cell, Date("yyyy-MM-dd HH:mm" if timed else "yyyy-MM-dd"))
            self._show(cell, "date_format")
        elif isinstance(value, dt.timedelta):
            cell.kind, cell.double = codec.DURATION, value.total_seconds()
            if cell.duration_format is None:
                self._add_format(cell, Duration())
            self._show(cell, "duration_format")
        else:
            raise TypeError(f"a cell cannot hold {type(value).__name__}")

    def write_rows(self, top: int, left: int, rows: Iterable[Sequence[Input]]) -> None:
        """Set a block of values. Plain numbers and texts in fresh cells take a short path."""
        self._check_unlocked()
        grid_rows, touch = self.grid.rows, self.grid.touch
        number_head = bytes((codec.VERSION, codec.NUMBER, 0, 0, 0, 0, 0, 0)) + (1).to_bytes(4, "little")
        text_head = bytes((codec.VERSION, codec.TEXT, 0, 0, 0, 0, 0, 0)) + (8).to_bytes(4, "little")
        keep_text = self.list("string").acquire
        pack_number = decimal128.pack
        for row, values in enumerate(rows, top):
            cells = grid_rows.get(row)
            if cells is None:
                cells = grid_rows[row] = {}
            touch(row)
            for column, value in enumerate(values, left):
                kind = type(value)
                if column not in cells:
                    if value is None:
                        continue
                    if kind is int or kind is float:
                        cells[column] = number_head + pack_number(value)  # type: ignore[arg-type]
                        continue
                    if kind is str and value[:1] != "=":  # type: ignore[index]
                        cells[column] = text_head + keep_text(value).to_bytes(4, "little")
                        continue
                self.set_value(row, column, value)
        self.values_changed = True

    def _show(self, cell: CellData, slot: str) -> None:
        """Make a format slot the one that the cell shows, if it is set."""
        cell.format_kind = codec.FORMAT_SLOTS[slot] if getattr(cell, slot) is not None else None

    def _release_content(self, cell: CellData) -> None:
        if cell.formula is not None:
            self.formulas_changed = True
        for name in _CONTENT:
            self._release(cell, name)

    def _release(self, cell: CellData, name: str) -> None:
        key = getattr(cell, name)
        if key is None:
            return
        entries = self.list(_CELL_LISTS[name])
        content = entries.get(key)
        if entries.release(key) and name in _OWNED:
            self._orphans.add(content)
        setattr(cell, name, None)

    def _set_rich_text(self, cell: CellData, row: int, column: int, value: RichText) -> None:
        base = self.style_id(row, column, "text_style")
        home = self.list("rich_text").identifier
        storage = self.context.text.create(value, kind="CELL", style=base, near=home)
        payload = new("RichText")
        payload.text.id = storage
        payload.cell.packed = 0xFFFFFF
        payload.cell.cell.column = 0x7FFF
        payload.cell.cell.row = 0x7FFFFFFF
        reference = self.store.add(payload, near=home)
        cell.kind = codec.RICH_TEXT
        cell.rich_text = self.list("rich_text").acquire(reference.id, share=False)

    # -- formulas -------------------------------------------------------------

    def formula(self, row: int, column: int) -> str | None:
        cell = self.grid.read(row, column)
        if cell is None:
            return None
        record = self.list("formula").get(cell.formula)
        if record is None or spill_owner(record):
            return None
        return render(record, row, column, self.names)

    def spilled_from(self, row: int, column: int) -> tuple[int, int] | None:
        """Return the cell whose formula fills this one."""
        cell = self.grid.read(row, column)
        record = None if cell is None else self.list("formula").get(cell.formula)
        return None if record is None else spill_owner(record)

    @property
    def names(self) -> Any:
        return self.context.names.within(self.uid)

    def _set_formula(self, cell: CellData, row: int, column: int, text: str) -> None:
        try:
            record = parse(text, row, column, self.names)
        except FormulaError as error:
            if cell.is_blank:
                self.grid.put(row, column, None)
            raise error
        cell.formula = self.list("formula").acquire(record)
        cell.kind = codec.EMPTY
        self.formulas_changed = True

    def formulas(self) -> Iterator[tuple[int, int, Any]]:
        """Yield (row, column, record) of every formula, by row."""
        entries = self.list("formula")
        for row in sorted(self.grid.rows):
            for column, cell in sorted(self.grid.rows[row].items()):
                key = codec.raw_field(cell, _FORMULA_LIST_FLAG) if type(cell) is bytes else cell.formula  # type: ignore[union-attr]
                record = entries.get(key)
                if record is not None:
                    yield row, column, record

    # -- results of formulas ------------------------------------------------------

    @property
    def errors(self) -> dict[Place, str]:
        """Why formulas failed the last time that they were calculated."""
        if self._errors is None:
            self._errors = self.context.engine.errors(self.uid)
        return self._errors

    @errors.setter
    def errors(self, found: dict[Place, str]) -> None:
        self._errors = found

    @property
    def spills(self) -> dict[Place, list[Place]]:
        """Cells that the formula in another cell fills, by that cell."""
        if self._spills is None:
            self._spills = {}
            entries = self.list("formula")
            if any(spill_owner(entries[key]) for key in entries):
                for row, column, record in self.formulas():
                    owner = spill_owner(record)
                    if owner is not None:
                        self._spills.setdefault(owner, []).append((row, column))
        return self._spills

    def _drop_spill(self, owner: Place) -> None:
        for place in self.spills.pop(owner, ()):
            self.set_value(*place, None)

    def store_result(self, row: int, column: int, value: Input, form: Format | None) -> None:
        """Put the result of a formula into its cell. ``form`` is the format that the result brings."""
        if type(old := self.value(row, column)) is type(value) and old == value:
            return
        cell = self.grid.edit(row, column)
        self._release(cell, "string")
        cell.decimal = cell.double = cell.seconds = None
        if not cell.explicit and form is not None and form != self.format(row, column):
            for slot in codec.FORMAT_SLOTS:
                self._release(cell, slot)
            self._add_format(cell, form)
            cell.format_kind = codec.FORMAT_SLOTS[form.slot]
        self.values_changed = True
        if isinstance(value, CellError):
            cell.kind = codec.ERROR
        elif value is None:
            cell.kind = codec.EMPTY
        else:
            self._set_plain(cell, value)

    def store_spill(self, owner: tuple[int, int], row: int, column: int) -> None:
        """Mark a cell as filled by the formula in another cell."""
        cell = self.grid.edit(row, column)
        record = spilled_formula(*owner)
        if self.list("formula").get(cell.formula) != record:
            self._release_content(cell)
            cell.kind = codec.EMPTY
            cell.formula = self.list("formula").acquire(record)
            self.formulas_changed = True
            self._spills = None

    def move_references(self, moves: Callable[[Any], Any], own: tuple[Any, Any] | None) -> None:
        """Update the formulas after lines moved here (``own``) or in another table."""
        entries = self.list("formula")
        for row in list(self.grid.rows):
            for column in list(self.grid.rows[row]):
                cell = self.grid.rows[row][column]
                key = codec.raw_field(cell, _FORMULA_LIST_FLAG) if type(cell) is bytes else cell.formula  # type: ignore[union-attr]
                if key is None or entries.get(key) is None:
                    continue
                # Lines have moved already: find where this cell was.
                old = (own[0](row), own[1](column)) if own else (row, column)
                record = type(entries[key])()
                record.CopyFrom(entries[key])
                if follow(record, old, (row, column), moves):
                    decoded = self.grid.edit(row, column)
                    entries.release(key)
                    decoded.formula = entries.acquire(record)
                    self.formulas_changed = True

    # -- formats and controls ---------------------------------------------------

    def shown_format(self, row: int, column: int) -> Format | None:
        """Return the format that shows the value, also of a cell with a control."""
        cell = self.grid.read(row, column)
        slot = None if cell is None else SLOT_OF_KIND.get(cell.format_kind)
        record = self.list("format").get(getattr(cell, slot)) if slot else None
        return self.context.decode_format(record) if record is not None else None

    def format(self, row: int, column: int) -> Format | None:
        """Return the format or control that the user chose, or the one that shows the value."""
        cell = self.grid.read(row, column)
        if cell is None:
            return None
        value = self.shown_format(row, column)
        control = self.list("control").get(cell.control)
        if control is not None:
            limits = control.minimum, control.maximum, control.increment
            inner = {"format": value} if value is not None else {}
            if control.kind == SLIDER:
                return Slider(*limits, **inner)
            if control.kind == STEPPER:
                return Stepper(*limits, **inner)
            if control.kind == RATING:
                return Rating()
            if control.kind == POPUP:
                menu = self.store[control.choices]
                return PopUp(menu_items(menu), not control.no_blank)
        return value

    def set_format(self, row: int, column: int, value: Format | None) -> None:
        if value is not None and not isinstance(value, Format):
            raise TypeError(f"a format is an object such as Currency('EUR') or Date('d. M. yyyy'), not {value!r}")
        cell = self.grid.edit(row, column)
        self._release(cell, "control")
        for slot in codec.FORMAT_SLOTS:
            self._release(cell, slot)
        cell.format_kind = None
        cell.explicit = 0
        shown = value
        if isinstance(value, (Slider, Stepper, Rating, PopUp)) or (
            value is not None and value.slot == "boolean_format"
        ):
            menu = None
            if isinstance(value, PopUp):
                menu = self._menu(value)
                shown = None
            elif isinstance(value, (Slider, Stepper)):
                shown = value.format
            cell.control = self.list("control").acquire(control_record(value, menu))  # type: ignore[arg-type]
        if shown is not None:
            self._add_format(cell, shown)
            slot = shown.slot
            cell.explicit = codec.EXPLICIT_FORMAT[slot]
            cell.format_kind = codec.FORMAT_SLOTS[slot]
        if cell.kind in _NUMERIC_KINDS:
            is_money = shown is not None and shown.slot == "currency_format"
            cell.kind = codec.CURRENCY if is_money else codec.NUMBER
        if cell.kind == codec.EMPTY:
            self._first_value(cell, value)
        if cell.is_blank:
            self.grid.put(row, column, None)

    def _first_value(self, cell: CellData, control: Format | None) -> None:
        """Give an empty cell with a control the value that the app would give it."""
        if isinstance(control, (Slider, Stepper)):
            cell.kind, cell.decimal = codec.NUMBER, decimal128.pack(control.minimum)
        elif isinstance(control, Rating):
            cell.kind = codec.EMPTY
        elif control is not None and control.slot == "boolean_format":
            cell.kind, cell.double = codec.BOOLEAN, 0.0

    def _add_format(self, cell: CellData, value: Format) -> None:
        setattr(cell, value.slot, self.list("format").acquire(self.context.encode_format(value)))

    def _menu(self, control: PopUp) -> int:
        home = self.list("control").identifier
        record = menu_record(control)
        for entry in self.list("control"):
            spec = self.list("control")[entry]
            if spec.kind == POPUP and self.store[spec.choices] == record:
                return spec.choices.id
        return self.store.add(record, near=home).id

    # -- styles ---------------------------------------------------------------

    def region(self, row: int, column: int) -> str:
        model = self.model
        if row < model.header_row_count:
            return "header_row"
        if row >= model.row_count - model.footer_row_count:
            return "footer_row"
        return "header_column" if column < model.header_column_count else "body"

    def region_style(self, region: str, field: str) -> int:
        model = self.model
        if field == "text_style":
            return getattr(model, f"{region}_text_style").id
        return getattr(model, f"{region}_cell_style").id

    def style_id(self, row: int, column: int, field: str) -> int:
        """Return the style in force. ``field`` is ``cell_style`` or ``text_style``."""
        cell = self.grid.read(row, column)
        key = getattr(cell, field) if cell is not None else None
        if key is not None:
            return self.list("style")[key]
        return self.region_style(self.region(row, column), field)

    def set_style_id(self, row: int, column: int, field: str, style: int | None) -> None:
        cell = self.grid.edit(row, column)
        self._release(cell, field)
        if style is not None:
            setattr(cell, field, self.list("style").acquire(style))
        if cell.is_blank:
            self.grid.put(row, column, None)

    # -- comments ---------------------------------------------------------------

    def comment(self, row: int, column: int) -> int | None:
        cell = self.grid.read(row, column)
        return None if cell is None else self.list("comment").get(cell.comment)

    def set_comment(self, row: int, column: int, value: Any) -> None:
        cell = self.grid.edit(row, column)
        self._release(cell, "comment")
        if value is not None:
            comments = self.list("comment")
            made = self.context.comments.create(value, comments.identifier)
            cell.comment = comments.acquire(made, share=False)
        if cell.is_blank:
            self.grid.put(row, column, None)

    # -- highlighting -----------------------------------------------------------

    def highlighting(self, row: int, column: int) -> int | None:
        cell = self.grid.read(row, column)
        return None if cell is None else self.list("highlighting").get(cell.highlighting)

    def set_highlighting(self, row: int, column: int, rules: int | None) -> None:
        cell = self.grid.edit(row, column)
        entries = self.list("highlighting")
        old = entries.get(cell.highlighting)
        if entries.release(cell.highlighting):
            self._orphans.add(old)
        cell.highlighting = entries.acquire(rules) if rules is not None else None
        cell.highlighting_rule = 15 if rules is not None else None
        self.values_changed = True
        if cell.is_blank:
            self.grid.put(row, column, None)

    # -- whole cells ------------------------------------------------------------

    def clear(self, row: int, column: int) -> None:
        """Remove a cell with all it holds."""
        cell = self.grid.read(row, column)
        if cell is None:
            return
        if cell.formula is not None:
            self._drop_spill((row, column))
        self._release_content(cell)
        for name in _CELL_LISTS:
            self._release(cell, name)
        self.grid.put(row, column, None)
        self.values_changed = True

    # -- merges -----------------------------------------------------------------

    @cached_property
    def merges(self) -> dict[int, Area]:
        """Merged areas by the index of their formula."""
        found: dict[int, Area] = {}
        for pair in self.model.merged_ranges.areas.formulas:
            covered = pair.formula.tokens.tokens[0].range
            if not covered.HasField("rows") or not covered.HasField("columns"):
                continue
            spans = [(s.first, s.last if s.HasField("last") else s.first)
                     for s in (covered.rows, covered.columns)]  # fmt: skip
            (top, bottom), (left, right) = spans
            found[pair.key] = Area(top, left, bottom, right)
        return found

    def write_merges(self) -> None:
        owner = self.edit_model().merged_ranges
        if not owner.HasField("uuid"):
            owner.uuid.CopyFrom(new("UuidWords", **cf_uuid((self.uid[0] + 5, self.uid[1]))))
        store = owner.areas
        del store.formulas[:]
        formulas = []
        for index, area in sorted(self.merges.items()):
            formula = area_formula(area, self.uid)
            store.formulas.add(key=index, formula=formula)
            formulas.append((0, index, formula))
        store.next_key = max(self.merges, default=-1) + 1
        self.context.engine.write(self.uid, formulas, kind=5)

    # -- rows and columns -------------------------------------------------------

    def _bucket(self, axis: int) -> int:
        store = self.model.data
        return (store.row_sizes.sizes if axis == 0 else store.column_sizes).id

    @cached_property
    def _headers(self) -> tuple[dict[int, Any], dict[int, Any]]:
        return tuple({h.index: h for h in self.store[self._bucket(axis)].lines} for axis in (0, 1))  # type: ignore[return-value]

    def line(self, axis: int, index: int) -> Any:
        """Return the stored facts of a row (axis 0) or column (axis 1), or None."""
        return self._headers[axis].get(index)

    def edit_line(self, axis: int, index: int) -> Any:
        bucket = self.store.edit(self._bucket(axis))
        header = self._headers[axis].get(index)
        if header is None:
            header = bucket.lines.add(index=index, size=0, hidden=0, cell_count=0)
            self._headers[axis][index] = header
        self.changed = True
        return header

    @cached_property
    def _uid_map(self) -> int:
        return self.model.line_uuids.id

    def line_uids(self, axis: int) -> list[Any]:
        """Return the UUID of every row or column, in order."""
        record = self.store[self._uid_map]
        name = ("row", "column")[axis]
        uids = getattr(record, f"{name}_uuids")
        return [uids[i] for i in getattr(record, f"{name}_order")]

    def set_line_uids(self, axis: int, uids: list[Any]) -> None:
        write_uids(self.store.edit(self._uid_map), axis, uids)
        self._hidden.pop(axis, None)

    def hidden_lines(self, axis: int) -> set[int]:
        """Return the rows or columns that are hidden, by hand or by a filter."""
        if axis not in self._hidden:
            states = self.model.hidden_lines.lines
            if self.model.HasField("hidden_lines"):
                extent = states.columns if axis else states.rows
                hidden = {key(state.uuid) for state in extent.lines if state.hidden_by_user or state.hidden_by_filter}
                uids = enumerate(self.line_uids(axis)) if hidden else ()
                self._hidden[axis] = {index for index, uid in uids if key(uid) in hidden}
            else:
                self._hidden[axis] = {i for i, header in self._headers[axis].items() if header.hidden}
        return self._hidden[axis]

    def filtered_rows(self) -> set[int]:
        """Return the rows that a filter hides."""
        states = self.model.hidden_lines.lines
        if not states.HasField("rows"):
            return set()
        extent = states.rows
        hidden = {key(s.uuid) for s in extent.lines if s.hidden_by_filter}
        return {index for index, uid in enumerate(self.line_uids(0)) if key(uid) in hidden} if hidden else set()

    def set_hidden(self, axis: int, index: int, hidden: bool) -> None:
        known = self.hidden_lines(axis)
        self.edit_line(axis, index).hidden = int(hidden)
        self.values_changed = True  # Charts leave out hidden cells.
        if self.model.HasField("hidden_lines"):
            states = self.edit_model().hidden_lines.lines
            extent = states.columns if axis else states.rows
            uid, entry = self.line_uids(axis)[index], None
            if index in known:
                entry = next((state for state in extent.lines if state.uuid == uid), None)
            if hidden and entry is None:
                entry = extent.lines.add(uuid=uid)
            if entry is not None:
                entry.hidden_by_user = hidden
                if entry.hidden_by_filter:
                    self.edit_line(axis, index).hidden = 1 if hidden else 2
                    return
                if not hidden:
                    extent.lines.remove(entry)
        (known.add if hidden else known.discard)(index)

    def start(self, rows: int, columns: int) -> None:
        """Give a new, empty table its size."""
        for axis, size in enumerate((rows, columns)):
            self.set_line_uids(axis, [])
            bucket = self.store.edit(self._bucket(axis))
            del bucket.lines[:]
            self.grow(axis, size)

    def grow(self, axis: int, size: int) -> None:
        """Add empty lines at the end. Nothing moves, so this is much cheaper than ``restructure``."""
        self._check_unlocked()
        old = self.line_uids(axis)
        self.set_line_uids(axis, old + [new_uuid() for _ in range(size - len(old))])
        setattr(self.edit_model(), ("row_count", "column_count")[axis], size)
        self.borders.resize(self.rows, self.columns)
        self.changed = self.formulas_changed = True

    def restructure(self, axis: int, sources: list[int | None], *, follow: bool = True) -> None:
        """Rebuild the rows (axis 0) or columns (axis 1) of the table.

        ``sources[new index]`` is the old index of each line, or None for a new line. This
        one step covers inserting, removing, moving and sorting. ``follow`` makes formulas
        point to the same cells as before; a sort leaves them as they are, like the app.
        """
        self._check_unlocked()
        for owner in list(self.spills):  # The app and calculate() fill the cells again.
            self._drop_spill(owner)
        self._errors, self._spills = {}, None
        size = (self.rows, self.columns)[axis]
        targets = {old: at for at, old in enumerate(sources) if old is not None}

        def move(old: int) -> int | None:
            return targets.get(old) if 0 <= old < size else old

        if len(targets) < size:
            for place in [place for place in self.grid if place[axis] not in targets]:
                self.clear(*place)
        self.grid.remap(axis, move)

        uids = self.line_uids(axis)
        self.set_line_uids(axis, [new_uuid() if old is None else uids[old] for old in sources])
        headers = {targets[i]: h for i, h in self._headers[axis].items() if i in targets}
        kept = []
        for index, header in sorted(headers.items()):
            copy = type(header)()
            copy.CopyFrom(header)
            copy.index = index
            kept.append(copy)
        bucket = self.store.edit(self._bucket(axis))
        del bucket.lines[:]
        bucket.lines.extend(kept)
        self.__dict__.pop("_headers", None)

        model = self.edit_model()
        setattr(model, ("row_count", "column_count")[axis], len(sources))
        self.borders.remap(axis, move)
        self.borders.resize(self.rows, self.columns)
        if self.merges:
            self._move_merges(axis, move)
        self.changed = self.values_changed = self.formulas_changed = True
        self.context.names.forget()
        if follow:
            self._follow_moves(axis, move, [size if old is None else old for old in sources])

    def _move_merges(self, axis: int, move: Callable[[int], int | None]) -> None:
        moved = {}
        for index, area in self.merges.items():
            lines = range(area.top, area.bottom + 1) if axis == 0 else range(area.left, area.right + 1)
            places = [p for p in map(move, lines) if p is not None]
            if not places:
                continue
            first, last = min(places), max(places)
            new_area = (
                Area(first, area.left, last, area.right) if axis == 0 else Area(area.top, first, area.bottom, last)
            )
            if new_area.rows * new_area.columns > 1:
                moved[index] = new_area
        self.merges = moved
        self.write_merges()

    def _follow_moves(self, axis: int, move: Callable[[int], int | None], origins: list[int]) -> None:
        def same(index: int) -> int:
            return index

        def origin(index: int) -> int:
            return origins[index]

        here = (move, same) if axis == 0 else (same, move)
        back = (origin, same) if axis == 0 else (same, origin)
        for table in self.context.names.tables():
            if table is self:
                table.move_references(lambda uid: here if uid in (None, self.uid) else None, back)
            else:
                table.move_references(lambda uid: here if uid == self.uid else None, None)
        self.context.follow_charts(lambda uid: here if uid == self.uid else None)

    # -- save -------------------------------------------------------------------

    def flush(self) -> bool:
        """Write all changes to the records. Return True if values may need calculation."""
        needs_calculation = self.values_changed or self.formulas_changed
        engine = self.context.engine
        if needs_calculation and is_grouped(self):
            write_groups(self)
            self.formulas_changed |= self.refers_to_groups({group_owner(self)})
        if self.formulas_changed:
            model = self.model
            engine.write(
                self.uid,
                self.formulas(),
                size=(self.rows, self.columns),
                headers=(model.header_row_count, model.header_column_count),
                find_group=self.context.names.group_cells,
            )
        self._write_other_graphs(engine)
        if self.grid.is_changed or self.changed:
            self._count_cells()
            self.grid.flush(self.edit_model().data)
        for entries in self._lists.values():
            entries.flush()
        self.store.drop(*self._orphans)
        self._orphans.clear()
        self.formulas_changed = self.values_changed = self.changed = False
        self.highlighting_changed = self.filters_changed = False
        return needs_calculation

    def refers_to_groups(self, owners: set[Uid]) -> bool:
        """Tell whether a formula here refers to a group of these categories."""
        entries = self.list("formula")
        found = (reference for number in entries for reference in group_references(entries[number]))
        return any(key(reference.grouping_uuid) in owners for reference in found)

    def _write_other_graphs(self, engine: Any) -> None:
        if self.highlighting_changed:
            engine.write(self.uid, self._highlighting_formulas(), kind=3)
        if self.filters_changed:
            engine.write(self.uid, filter_formulas(self), kind=4)

    def _highlighting_formulas(self) -> Iterator[tuple[int, int, Any]]:
        """Yield one entry per cell with rules: what its first rule reads."""
        rules = self.list("highlighting")
        for row, column in sorted(self.grid):
            cell = self.grid.read(row, column)
            if cell is not None and cell.highlighting is not None:
                first = self.store[rules[cell.highlighting]].rules.rules[0]
                yield row, column, first.test.formula

    def _count_cells(self) -> None:
        by_row = {row: len(cells) for row, cells in self.grid.rows.items()}
        by_column: dict[int, int] = {}
        for cells in self.grid.rows.values():
            for column in cells:
                by_column[column] = by_column.get(column, 0) + 1
        for axis, counts, size in ((0, by_row, self.rows), (1, by_column, self.columns)):
            headers = self._headers[axis]
            bucket = self.store.edit(self._bucket(axis))
            missing = [i for i in range(size) if i not in headers]
            for index in missing:
                headers[index] = bucket.lines.add(index=index, size=0, hidden=0, cell_count=0)
            if missing:
                ordered = sorted((_clone(h) for h in bucket.lines), key=lambda h: h.index)
                del bucket.lines[:]
                bucket.lines.extend(ordered)
                headers.clear()
                headers.update((h.index, h) for h in bucket.lines)
            for index, header in headers.items():
                header.cell_count = counts.get(index, 0)


def _clone(message: Any) -> Any:
    copy = type(message)()
    copy.CopyFrom(message)
    return copy
