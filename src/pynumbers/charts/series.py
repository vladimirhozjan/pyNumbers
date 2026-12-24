"""The series of a chart."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Literal, get_args

from ..core.checks import one_of
from ..core.schema import new
from ..drawing.shapes import _END_NAMES, _line_end
from ..formats import Format
from ..graphics import (
    Fill,
    FillLike,
    Shadow,
    Stroke,
    StrokeLike,
    fill_from_record,
    fill_to_record,
    parse_fill,
)
from .data import write_graph
from .formulas import chart_formula, chart_numbers
from .kinds import SERIES_TYPES, TWO_AXES, SeriesType, base_kind
from .properties import SCOPES, SERIES_FORMAT, Settings, read_format, write_format

# Kind of series → setting that gives its symbols the colour of the line.
_SYMBOL_LIKE_LINE = {
    "area": "field_64",
    "stacked_area": "field_64",
    "bubble": "field_65",
    "line": "field_66",
    "mixed_area": "field_67",
    "mixed_line": "field_68",
    "scatter": "field_69",
    "radar": "field_179",
}

if TYPE_CHECKING:
    from ..tables.cells import CellRange
    from .chart import Chart

Symbol = Literal["none", "circle", "triangle", "triangle_down", "square", "diamond", "cross", "plus"]
_SYMBOLS: tuple[Symbol, ...] = get_args(Symbol)
Trend = Literal["none", "linear", "logarithmic", "polynomial", "power", "exponential", "moving_average"]
_TRENDS: tuple[Trend, ...] = get_args(Trend)
ErrorKind = Literal["fixed", "percent", "standard_deviation", "standard_error", "custom"]
_ERRORS: tuple[ErrorKind, ...] = get_args(ErrorKind)
_ERROR_FIELDS = {
    "fixed": "value_error_bar_fixed",
    "percent": "value_error_bar_percent",
    "standard_deviation": "value_error_bar_deviations",
}


class Series:
    """One series of a chart, or one slice of a pie."""

    __slots__ = ("chart", "index")

    def __init__(self, chart: Chart, index: int) -> None:
        self.chart = chart
        self.index = index

    @property
    def _scope(self) -> str:
        kind = base_kind(self.chart.kind)
        return f"mixed_{self.type}" if kind in TWO_AXES else kind

    def _settings(self, scope: str | None = None) -> Settings:
        def references(edit: int | None) -> tuple[Any, Any]:
            chart = self.chart._edit_chart() if edit is not None else self.chart._chart
            theme = chart.series_theme_styles
            own = _slot(chart.series_styles, self.index, edit == 0)
            if own is None or not own.id:
                default = theme[self.index % len(theme)]
                if edit == 0:
                    own.CopyFrom(default)
                else:
                    own = default
            other = _slot(chart.series_settings, self.index, edit == 1)
            return own, other if other is not None else new("ObjectLink", id=0)

        return Settings(
            self.chart._store,
            self.chart._context.styles,
            ("SeriesStyle", "SeriesSettings"),
            references,
            SCOPES[scope or self._scope],
        )

    # -- data -----------------------------------------------------------------------

    @property
    def name(self) -> str:
        names = self.chart._chart.data.series_names
        return names[self.index] if self.index < len(names) else ""

    @property
    def values(self) -> list[float | None]:
        """Values as last calculated."""
        found: list[float | None] = []
        for cell in self.chart._chart.data.series[self.index].values:
            fields = cell.ListFields()
            found.append(fields[0][1] if fields else None)
        return found

    # -- type and axis ----------------------------------------------------------------

    @property
    def type(self) -> SeriesType:
        """Type of the series in a mixed or two-axis chart."""
        return SERIES_TYPES[self._settings("mixed_column").get("type", 0)]

    @type.setter
    def type(self, value: SeriesType) -> None:
        if self.chart.kind not in TWO_AXES:
            raise ValueError("only mixed and two_axis charts have a type for each series")
        self._settings("mixed_column").set("type", one_of(value, SERIES_TYPES, "type"))

    @property
    def on_second_axis(self) -> bool:
        return self._settings("mixed_column").get("on_second_axis", 0) == 1

    @on_second_axis.setter
    def on_second_axis(self, value: bool) -> None:
        self._settings("mixed_column").set("on_second_axis", int(value))

    # -- look -----------------------------------------------------------------------

    @property
    def fill(self) -> Fill | None:
        """Fill of the columns, bars, areas or slices. For lines use ``stroke``."""
        settings = self._settings()
        name = "{}_symbol_fill" if self._has_symbols_only else "{}_fill"
        fill = settings.get(name) if settings.has(name) else None
        return None if fill is None else fill_from_record(fill, self.chart._store)

    @fill.setter
    def fill(self, value: FillLike) -> None:
        fill = parse_fill(value)
        kind = self.chart.kind
        if kind.endswith("_3d"):
            self._settings().set("{}_fill", fill_to_record(fill, self.chart._store))
            base = base_kind(kind).removeprefix("stacked_").replace("donut", "pie")
            self._set_3d_fill(base, fill)
            return
        if base_kind(kind) == "line" or self._scope == "mixed_line":
            raise ValueError("a line has no fill: use series.stroke, or series.symbol_fill for its data symbols")
        if self._has_symbols_only:
            self.symbol_fill = fill
            return
        self._settings().set("{}_fill", fill_to_record(fill, self.chart._store))

    @property
    def _has_symbols_only(self) -> bool:
        return self._scope in ("scatter", "bubble")

    @property
    def symbol_fill(self) -> Fill | None:
        """Fill of the data symbols, or None if they have the colour of the line."""
        settings = self._settings()
        fill = settings.get("{}_symbol_fill") if settings.has("{}_symbol_fill") else None
        is_own = fill is not None and not settings.get(_SYMBOL_LIKE_LINE[self._scope], False)
        return fill_from_record(fill, self.chart._store) if is_own else None

    @symbol_fill.setter
    def symbol_fill(self, value: FillLike) -> None:
        self._settings().set("{}_symbol_fill", fill_to_record(parse_fill(value), self.chart._store))
        self._settings().set(_SYMBOL_LIKE_LINE[self._scope], 0)

    def _set_3d_fill(self, base: str, fill: Fill) -> None:
        self._settings().set(f"{base}_fill_3d", fill_to_record(fill, self.chart._store))

    @property
    def stroke(self) -> Stroke | None:
        stroke = self._settings().get("{}_stroke")
        return None if stroke is None else Stroke.from_record(stroke)

    @stroke.setter
    def stroke(self, value: StrokeLike) -> None:
        self._settings().set("{}_stroke", Stroke.parse(value).to_record())
        if self._scope == "scatter":
            self._settings().set("{}_show_line", True)

    @property
    def shadow(self) -> Shadow | None:
        shadow = self._settings().get("{}_shadow")
        return None if shadow is None else Shadow.from_record(shadow)

    @shadow.setter
    def shadow(self, value: Shadow | str) -> None:
        self._settings().set("{}_shadow", Shadow.parse(value).to_record())

    @property
    def opacity(self) -> float:
        return round(self._settings().get("any_opacity", 1.0), 4)

    @opacity.setter
    def opacity(self, value: float) -> None:
        self._settings().set("any_opacity", value)

    @property
    def symbol(self) -> Symbol:
        """Data symbol of lines, areas, scatter and radar charts."""
        settings = self._settings()
        if not settings.has("{}_show_symbol") or not settings.get("{}_show_symbol", True):
            return "none"
        number = settings.get("{}_symbol", 1)
        return _SYMBOLS[number] if number < len(_SYMBOLS) else "circle"

    @symbol.setter
    def symbol(self, value: Symbol) -> None:
        settings, number = self._settings(), one_of(value, _SYMBOLS, "symbol")
        settings.set("{}_show_symbol", value != "none")
        settings.set("{}_symbol", number)

    @property
    def symbol_size(self) -> float:
        return self._settings().get("{}_symbol_size", 6.0)

    @symbol_size.setter
    def symbol_size(self, value: float) -> None:
        self._settings().set("{}_symbol_size", value)

    @property
    def curved(self) -> bool:
        """Join the points with a curve in place of straight lines."""
        return self._settings().get("{}_curved", 0) == 2

    @curved.setter
    def curved(self, value: bool) -> None:
        self._settings().set("{}_curved", 2 if value else 1)

    @property
    def explosion(self) -> float:
        """Distance of a slice from the middle of a pie, as a part of the radius."""
        return round(self._settings("pie").get("pie_explosion", 0.0), 4)

    @explosion.setter
    def explosion(self, value: float) -> None:
        self._settings("pie").set("pie_explosion", value)

    # -- labels ------------------------------------------------------------------------

    @property
    def value_labels(self) -> bool:
        """Show the value of each point."""
        return bool(self._settings().get("{}_value_labels", False))

    @value_labels.setter
    def value_labels(self, value: bool) -> None:
        self._settings().set("{}_value_labels", value)

    @property
    def name_labels(self) -> bool:
        """Show the name of each slice, bubble or point."""
        settings = self._settings()
        return settings.has("{}_name_labels") and bool(settings.get("{}_name_labels", False))

    @name_labels.setter
    def name_labels(self, value: bool) -> None:
        self._settings().set("{}_name_labels", value)

    @property
    def label_format(self) -> Format | None:
        return read_format(self._settings(), SERIES_FORMAT)

    @label_format.setter
    def label_format(self, value: Format | None) -> None:
        write_format(self._settings(), SERIES_FORMAT, value)

    # -- trend line and error bars -------------------------------------------------------

    @property
    def trend_line(self) -> Trend:
        settings = self._settings()
        return _TRENDS[settings.get("trend_line_kind", 0)] if settings.get("show_trend_line", False) else "none"

    def set_trend_line(
        self,
        kind: Trend = "linear",
        *,
        label: str | None = None,
        show_equation: bool = False,
        show_r_squared: bool = False,
        order: int = 2,
        period: int = 2,
        stroke: StrokeLike | None = None,
    ) -> None:
        """Add a trend line. ``order`` is for polynomials, ``period`` for the moving average."""
        settings, number = self._settings(), one_of(kind, _TRENDS, "kind")
        settings.set("show_trend_line", kind != "none")
        settings.set("trend_line_kind", number)
        settings.set("trend_line_order", order)
        settings.set("trend_line_period", period)
        settings.set("show_trend_line_equation", show_equation)
        settings.set("show_trend_line_r_squared", show_r_squared)
        settings.set("show_trend_line_label", label is not None)
        settings.set("trend_line_label", label or "")
        if stroke is not None:
            settings.set("trend_line_stroke", Stroke.parse(stroke).to_record())

    def set_error_bars(
        self,
        kind: ErrorKind = "fixed",
        value: float = 1.0,
        *,
        direction: Literal["both", "positive", "negative"] = "both",
        positive: Sequence[float] | CellRange = (),
        negative: Sequence[float] | CellRange = (),
        stroke: StrokeLike | None = None,
        end: str | None = None,
    ) -> None:
        """Add error bars.

        ``custom`` takes one ``positive`` and one ``negative`` value for each point, as numbers or
        as cells: ``positive=table["D2:D9"]``.
        """
        settings = self._settings()
        settings.set("show_value_error_bars", True)
        settings.set("value_error_bar_direction", one_of(direction, ("both", "positive", "negative"), "direction") + 1)
        settings.set("value_error_bar_kind", one_of(kind, _ERRORS, "kind") + 1)
        if kind in _ERROR_FIELDS:
            settings.set(_ERROR_FIELDS[kind], value)
        if kind == "custom":
            self._set_custom_errors("plus", positive)
            self._set_custom_errors("minus", negative)
        if stroke is not None:
            settings.set("value_error_bar_stroke", Stroke.parse(stroke).to_record())
        if end is not None:
            settings.set("value_error_bar_end", _line_end(end, "ChartSymbol", "size"))

    def _set_custom_errors(self, sign: str, values: Sequence[float] | CellRange) -> None:
        area = getattr(values, "area", None)
        if area is None:
            formula = chart_numbers([float(value) for value in values] or [0.0])  # type: ignore[union-attr, arg-type]
        else:
            formula = chart_formula(area, values.table._data.uid)  # type: ignore[union-attr]
        record = self.chart._store.edit(self.chart._chart.formulas)
        getattr(record.formulas, f"value_error_bar_{sign}")[self.index].CopyFrom(formula)
        write_graph(self.chart._context, record)

    def remove_error_bars(self) -> None:
        self._settings().set("show_value_error_bars", False)

    @property
    def error_bars(self) -> tuple[str, float, str] | None:
        """Error bars as (kind, value, end mark), or None."""
        settings = self._settings()
        if not settings.get("show_value_error_bars", False):
            return None
        kind = _ERRORS[settings.get("value_error_bar_kind", 1) - 1]
        value = settings.get(_ERROR_FIELDS[kind], 0.0) if kind in _ERROR_FIELDS else 0.0
        end = settings.get("value_error_bar_end")
        name = end.name if end is not None else "line"
        return kind, round(value, 4), _END_NAMES.get(name, name)

    def __repr__(self) -> str:
        return f"<Series {self.name!r}>"


def _slot(array: Any, index: int, edit: bool) -> Any:
    """Return the reference at an index of a sparse array."""
    for entry in array.items:
        if entry.index == index:
            return entry.object
    if not edit:
        return None
    array.count = max(array.count, index + 1)
    return array.items.add(index=index, object={"id": 0}).object
