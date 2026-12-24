"""Chart settings. Numbers keeps them in records of their own: the look in one, all else in another.

A setting is named as in ``format/charts.proto``. Many exist once for each kind of chart, such as
``line_value_labels`` and ``pie_value_labels``; here ``{}_value_labels`` stands for all of them.
:class:`Settings` finds the right field, and the record that it is in.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from functools import cache
from typing import Any, NamedTuple

from ..core.schema import message_class, new
from ..core.store import ObjectStore
from ..formats import Format, format_from_record
from ..styles import StyleSheet, style_head

# Kind of chart → words that stand for {} in field names, the most exact first.
SCOPES: dict[str, tuple[str, ...]] = {
    "column": ("column", "any"),
    "bar": ("bar", "column", "any"),
    "stacked_column": ("column", "any"),
    "stacked_bar": ("bar", "column", "any"),
    "line": ("line", "any"),
    "area": ("area", "any"),
    "stacked_area": ("area", "any"),
    "pie": ("pie", "any"),
    "donut": ("donut", "pie", "any"),
    "scatter": ("scatter", "any"),
    "bubble": ("bubble", "any"),
    "radar": ("radar", "any"),
    "mixed_column": ("mixed_column", "mixed", "any"),
    "mixed_line": ("mixed_line", "mixed", "any"),
    "mixed_area": ("mixed_area", "mixed", "any"),
    "value": ("value",),
    "category": ("category",),
}


@cache
def fields_of(kind: str, part: str) -> frozenset[str]:
    """Return the names of the settings in a record: ``part`` is the field that holds them."""
    holder = message_class(kind).DESCRIPTOR.fields_by_name[part].message_type
    return frozenset(holder.fields_by_name)


_PARTS = ("format", "values")


class Settings:
    """The settings of one part of a chart: the chart itself, an axis, a series or the legend.

    ``references`` returns the links to the record with the look (part 0) and to the one with all
    else (part 1). It gets the part that is about to change, or None to read.
    """

    def __init__(
        self,
        store: ObjectStore,
        styles: StyleSheet,
        kinds: tuple[str, str],
        references: Callable[[int | None], tuple[Any, Any]],
        scopes: Sequence[str] = ("any",),
    ) -> None:
        self._store = store
        self._styles = styles
        self._kinds = kinds
        self._references = references
        self._scopes = scopes

    def _field(self, name: str) -> tuple[int, str]:
        for scope in self._scopes:
            full = name.format(scope)
            for part, kind in enumerate(self._kinds):
                if full in fields_of(kind, _PARTS[part]):
                    return part, full
        raise KeyError(f"this kind of chart has no setting {name.removeprefix('{}_')!r}")

    def has(self, name: str) -> bool:
        try:
            self._field(name)
        except KeyError:
            return False
        return True

    def get(self, name: str, default: Any = None) -> Any:
        part, field = self._field(name)
        identifier = self._references(None)[part].id
        while identifier in self._store:
            record = self._store[identifier]
            values = getattr(record, _PARTS[part])
            if values.HasField(field):
                return getattr(values, field)
            identifier = style_head(record).parent.id
        return default

    def set(self, name: str, value: Any) -> None:
        part, field = self._field(name)
        target = getattr(self._editable(part), _PARTS[part])
        if value is None:
            target.ClearField(field)
        elif hasattr(value, "DESCRIPTOR"):
            getattr(target, field).CopyFrom(value)
        else:
            setattr(target, field, value)

    def _editable(self, part: int) -> Any:
        """Return a record that only this part of this chart uses."""
        reference = self._references(part)[part]
        if part == 1:
            if reference.id not in self._store:
                made = new(self._kinds[1])
                made.info.SetInParent()
                reference.CopyFrom(self._store.add(made, near=self._styles.identifier))
            return self._store.edit(reference.id)
        if not style_head(self._store[reference.id]).is_child:
            reference.id = self._styles.new_variation(reference.id)
        return self._store.edit(reference.id)


class FormatFields(NamedTuple):
    """The fields for the format of a label. Dates and durations have fields of their own."""

    kind: str
    number: str
    date: str
    duration: str


AXIS_FORMAT = FormatFields("value_format_kind", "value_format_copy", "date_format_copy", "duration_format")
SERIES_FORMAT = FormatFields(
    "{}_label_format_kind", "{}_label_format_copy", "any_label_date_format_copy", "any_label_duration_format"
)

# Format → code that says which of the format fields a label uses.
_FORMAT_CODES = {257: 2, 258: 4, 261: 5, 268: 7, 259: 3, 262: 6, 269: 8}


def write_format(settings: Settings, fields: FormatFields, value: Format | None) -> None:
    if value is None:
        settings.set(fields.kind, 0)
        return
    record = value.to_record()
    kind = record.kind
    name = {261: fields.date, 268: fields.duration}.get(kind, fields.number)
    settings.set(name, record)
    settings.set(fields.kind, _FORMAT_CODES.get(kind, 1))


def read_format(settings: Settings, fields: FormatFields) -> Format | None:
    code = settings.get(fields.kind, 0)
    if not code:
        return None
    name = {5: fields.date, 7: fields.duration}.get(code, fields.number)
    record = settings.get(name)
    return None if record is None else format_from_record(record, {})
