"""Reference lines: lines across a chart at a value or at a statistic of the data."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal, NamedTuple

from ..core.schema import new
from ..core.store import new_uuid
from ..graphics import Stroke, StrokeLike

if TYPE_CHECKING:
    from .chart import Chart

_VALUE_AXIS = 2  # axis_type_y

Statistic = Literal["average", "median", "minimum", "maximum"]
_TYPES: dict[str, int] = {"minimum": 1, "maximum": 2, "average": 3, "median": 4}
_CUSTOM = 5


class ReferenceLine(NamedTuple):
    """A line across a chart: ``value`` is a number or the name of a statistic."""

    value: float | str
    label: str | None


def add_reference_line(
    chart: Chart,
    value: float | Statistic,
    label: str | None,
    show_value: bool,
    stroke: StrokeLike | None,
    axis: int,
) -> None:
    if isinstance(value, str) and value not in _TYPES:
        raise ValueError(f"a reference line needs a number or one of {', '.join(_TYPES)}")
    store, styles = chart._store, chart._context.styles
    record = chart._edit().chart.reference_lines

    rest = new("ReferenceLineSettings")
    rest.info.SetInParent()
    values = rest.values
    values.kind = _TYPES[value] if isinstance(value, str) else _CUSTOM
    if not isinstance(value, str):
        values.value.value = float(value)
    values.field_2 = 1
    values.label = label or (value.capitalize() if isinstance(value, str) else "")
    values.show_label = label is not None or isinstance(value, str)
    values.show_value = show_value

    items = _of_axis(record.lines, axis).items
    item = items.add()
    item.settings.CopyFrom(store.add(rest, near=styles.identifier))
    item.uuid.CopyFrom(new_uuid())

    look = styles.new_variation(record.default_style.id)
    if stroke is not None:
        target = store.edit(look).format
        target.stroke.CopyFrom(Stroke.parse(stroke).to_record())
    looks = _of_axis(record.styles, axis).items
    looks.items.add(index=len(items) - 1).object.id = look
    looks.count = len(items)


def _of_axis(entries: Any, axis: int) -> Any:
    for entry in entries:
        if entry.axis.index == axis:
            return entry
    return entries.add(axis={"kind": _VALUE_AXIS, "index": axis})


def read_reference_lines(chart: Chart) -> list[ReferenceLine]:
    names = {number: name for name, number in _TYPES.items()}
    found = []
    for entry in chart._chart.reference_lines.lines:
        for item in entry.items:
            values = chart._store[item.settings].values
            number = values.kind
            value: float | str = names.get(number, values.value.value)
            label = values.label if values.show_label else None
            found.append(ReferenceLine(value, label))
    return found
