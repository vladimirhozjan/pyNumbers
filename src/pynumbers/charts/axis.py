"""The axes of a chart."""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING, Any, Literal

from ..core.schema import new
from ..formats import Format
from ..graphics import Stroke, StrokeLike
from ..values import to_seconds
from .properties import AXIS_FORMAT, SCOPES, Settings, read_format, write_format

if TYPE_CHECKING:
    from .chart import Chart


class Axis:
    """An axis of a chart."""

    __slots__ = ("_index", "_kind", "chart")

    def __init__(self, chart: Chart, kind: Literal["value", "category"], number: int) -> None:
        self.chart = chart
        self._kind = kind
        self._index = number

    def _settings(self) -> Settings:
        def references(edit: int | None) -> tuple[Any, Any]:
            chart = self.chart._edit_chart() if edit is not None else self.chart._chart
            if self._kind == "category":
                return chart.category_axis_style, chart.category_axis_settings
            return chart.value_axis_styles[self._index], chart.value_axis_settings[self._index]

        return Settings(
            self.chart._store,
            self.chart._context.styles,
            ("AxisStyle", "AxisSettings"),
            references,
            SCOPES[self._kind],
        )

    @property
    def title(self) -> str | None:
        settings = self._settings()
        return settings.get("{}_title", "") if settings.get("show_{}_title", False) else None

    @title.setter
    def title(self, value: str | None) -> None:
        settings = self._settings()
        settings.set("show_{}_title", value is not None)
        if value is not None:
            settings.set("{}_title", value)

    @property
    def labels(self) -> bool:
        """Whether the labels along the axis show."""
        return bool(self._settings().get("show_{}_labels", True))

    @labels.setter
    def labels(self, value: bool) -> None:
        self._settings().set("show_{}_labels", value)

    @property
    def label_angle(self) -> float:
        """Turn of the labels, in degrees."""
        return round(self._settings().get("{}_label_angle", 0.0), 3)

    @label_angle.setter
    def label_angle(self, degrees: float) -> None:
        self._settings().set("{}_label_angle", degrees)

    @property
    def line(self) -> bool:
        """Whether the axis line shows."""
        return bool(self._settings().get("show_{}_line", True))

    @line.setter
    def line(self, value: bool) -> None:
        self._settings().set("show_{}_line", value)

    def _bound(self, name: str) -> float | None:
        value = self._settings().get(name)
        return value.value if value is not None and value.HasField("value") else None

    def _set_bound(self, name: str, value: float | dt.date | None) -> None:
        record = None
        if value is not None:
            number = to_seconds(value) if isinstance(value, dt.date) else float(value)
            record = new("ChartNumber", value=number)
        self._settings().set(name, record)

    @property
    def minimum(self) -> float | None:
        """Lowest value, or None for automatic."""
        return self._bound("minimum")

    @minimum.setter
    def minimum(self, value: float | dt.date | None) -> None:
        self._set_bound("minimum", value)

    @property
    def maximum(self) -> float | None:
        """Highest value, or None for automatic."""
        return self._bound("maximum")

    @maximum.setter
    def maximum(self, value: float | dt.date | None) -> None:
        self._set_bound("maximum", value)

    @property
    def steps(self) -> int:
        """Number of major steps of a value axis."""
        return self._settings().get("steps", 4)

    @steps.setter
    def steps(self, value: int) -> None:
        self._settings().set("steps", value)

    @property
    def minor_steps(self) -> int:
        return self._settings().get("minor_steps", 1)

    @minor_steps.setter
    def minor_steps(self, value: int) -> None:
        self._settings().set("minor_steps", value)

    @property
    def scale(self) -> Literal["linear", "logarithmic", "percent"]:
        """Scale of a value axis."""
        return {2: "logarithmic", 3: "percent"}.get(self._settings().get("scale", 1), "linear")  # type: ignore[return-value]

    @scale.setter
    def scale(self, value: Literal["linear", "logarithmic", "percent"]) -> None:
        self._settings().set("scale", {"linear": 1, "logarithmic": 2, "percent": 3}[value])

    @property
    def format(self) -> Format | None:
        """Number format of the labels."""
        return read_format(self._settings(), AXIS_FORMAT)

    @format.setter
    def format(self, value: Format | None) -> None:
        write_format(self._settings(), AXIS_FORMAT, value)

    def _gridlines(self, size: str) -> Stroke | None:
        settings = self._settings()
        if not settings.get(f"show_{{}}_{size}gridlines", False):
            return None
        stroke = settings.get(f"{{}}_{size}gridlines")
        return Stroke() if stroke is None else Stroke.from_record(stroke)

    def _set_gridlines(self, size: str, value: bool | StrokeLike) -> None:
        settings = self._settings()
        settings.set(f"show_{{}}_{size}gridlines", value is not False and value is not None)
        if value is not None and not isinstance(value, bool):
            settings.set(f"{{}}_{size}gridlines", Stroke.parse(value).to_record())

    @property
    def gridlines(self) -> Stroke | None:
        """Lines at the major steps. Assign True, False or a line."""
        return self._gridlines("")

    @gridlines.setter
    def gridlines(self, value: Any) -> None:
        self._set_gridlines("", value)

    @property
    def minor_gridlines(self) -> Stroke | None:
        return self._gridlines("minor_")

    @minor_gridlines.setter
    def minor_gridlines(self, value: Any) -> None:
        self._set_gridlines("minor_", value)

    @property
    def tick_marks(self) -> Literal["none", "inside", "outside", "centered"]:
        settings = self._settings()
        if not settings.get("show_{}_tick_marks", False):
            return "none"
        return {1: "inside", 2: "outside", 3: "centered"}.get(settings.get("{}_tick_mark_kind", 2), "outside")  # type: ignore[return-value]

    @tick_marks.setter
    def tick_marks(self, value: Literal["none", "inside", "outside", "centered"]) -> None:
        settings = self._settings()
        settings.set("show_{}_tick_marks", value != "none")
        if value != "none":
            settings.set("{}_tick_mark_kind", {"inside": 1, "outside": 2, "centered": 3}[value])
