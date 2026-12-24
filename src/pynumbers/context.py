"""What all parts of one open document share."""

from __future__ import annotations

from functools import cached_property
from typing import Any

from .comments import CommentStorage
from .core.schema import new
from .core.store import DOCUMENT_ID, ObjectStore, new_uuid
from .engine import CalculationEngine
from .formats import CustomFormat, Format, custom_from_record, format_from_record
from .formula.render import uid_of
from .names import DocumentNames
from .styles import StyleSheet
from .tables.grouping import stored_groups
from .text import TextStorage

FORM = "FormSheet"


class Context:
    def __init__(self, store: ObjectStore) -> None:
        self.store = store

    @property
    def root(self) -> Any:
        """The ``Document``."""
        return self.store[DOCUMENT_ID]

    @property
    def locale(self) -> str:
        """Language and region of the document."""
        return self.root.settings.language_settings.locale

    def sheet_ids(self) -> list[int]:
        return [reference.id for reference in self.root.sheets]

    def sheet_record(self, identifier: int) -> Any:
        """Return the ``Sheet``; a form keeps it one level down."""
        record = self.store[identifier]
        return record.sheet if record.DESCRIPTOR.name == FORM else record

    def unlink_forms(self, table: tuple[int, int]) -> None:
        """Leave the forms of a table that is deleted without a table."""
        for identifier in self.store.find(FORM):
            if uid_of(self.store[identifier].table) == table:
                self.store.edit(identifier).ClearField("table")

    @cached_property
    def group_ids(self) -> dict[tuple[str, ...], Any]:
        """Identifiers of the groups in tables, by the values on the way to them."""
        return stored_groups(self.store)

    @cached_property
    def names(self) -> DocumentNames:
        return DocumentNames(self)

    @cached_property
    def styles(self) -> StyleSheet:
        return StyleSheet(self.store, self.root.style_register.id)

    @cached_property
    def comments(self) -> CommentStorage:
        return CommentStorage(self.store)

    @cached_property
    def text(self) -> TextStorage:
        return TextStorage(self.store, self.styles, self.comments)

    @cached_property
    def engine(self) -> CalculationEngine:
        return CalculationEngine(self.store)

    @property
    def template(self) -> Any:
        """What new objects start with: ``table``, ``chart``, ``drawing``, ``text`` and ``captions``."""
        return self.store[self.root.template_styles].template_styles

    @cached_property
    def table_presets(self) -> list[int]:
        """Objects of the table styles in the Format panel, in order."""
        return [r.id for r in self.template.table.presets]

    @cached_property
    def chart_presets(self) -> list[int]:
        """Objects of the chart styles in the Format panel, in order."""
        return [r.id for r in self.template.chart.presets]

    def follow_charts(self, moves: Any) -> None:
        """Update the charts after rows or columns of a table moved."""
        from .charts.data import follow_lines

        follow_lines(self, moves)

    def refresh_charts(self, tables: set[Any]) -> None:
        """Update the charts after cells of these tables changed."""
        from .charts.data import refresh

        refresh(self, tables)

    def apply_table_preset(self, model: Any, number: int) -> None:
        """Give a table all the styles of a preset."""
        presets = self.table_presets
        if not 0 <= number < len(presets):
            raise ValueError(f"the document has table styles 0 to {len(presets) - 1}")
        network = self.store[self.store[presets[number]].preset]
        for field, reference in network.ListFields():
            if field.name != "number":
                getattr(model, "style" if field.name == "table_style" else field.name).CopyFrom(reference)
        model.preset.id = presets[number]

    @cached_property
    def _custom_formats(self) -> dict[tuple[int, int], Any]:
        reference = self.root.settings.custom_formats
        if reference.id not in self.store:
            return {}
        listed = self.store[reference]
        return {(u.low, u.high): f for u, f in zip(listed.uuids, listed.formats, strict=True)}

    @property
    def custom_formats(self) -> list[CustomFormat]:
        return [custom_from_record(f) for f in self._custom_formats.values()]

    def decode_format(self, record: Any) -> Format | None:
        return format_from_record(record, self._custom_formats)

    def encode_format(self, value: Format) -> Any:
        """Return the format record for a cell. A custom format joins the document's list."""
        if not hasattr(value, "to_custom"):
            return value.to_record()
        custom = value.to_custom()
        uid = next((u for u, known in self._custom_formats.items() if known == custom), None)
        if uid is None:
            made = new_uuid()
            uid = made.low, made.high
            if self.root.settings.custom_formats.id not in self.store:
                reference = self.store.add(new("CustomFormats"))
                self.store.edit(DOCUMENT_ID).settings.custom_formats.CopyFrom(reference)
            listed = self.store.edit(self.root.settings.custom_formats)
            listed.uuids.add().CopyFrom(made)
            listed.formats.add().CopyFrom(custom)
            self._custom_formats[uid] = custom
        return new(
            "NumberFormat",
            kind=custom.format_kind,
            custom_format={"low": uid[0], "high": uid[1]},
        )
