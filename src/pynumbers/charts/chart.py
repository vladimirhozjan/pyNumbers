"""Charts: their data, kind, titles and look."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from ..core.schema import new
from ..drawing.base import Drawable
from ..formula.names import Uid
from ..graphics import Fill, FillLike, Stroke, StrokeLike, fill_from_record, fill_to_record, parse_fill
from ..styles import Style
from .axis import Axis
from .data import apply_preset, fill_chart, uid_of
from .formulas import area_of
from .kinds import KIND_NAMES, ChartKind, SeriesIn, base_kind, number_of
from .properties import SCOPES, Settings
from .references import ReferenceLine, Statistic, add_reference_line, read_reference_lines
from .series import Series

if TYPE_CHECKING:
    from ..tables.cells import CellRange


class Chart(Drawable):
    """A chart of table cells. It follows the cells when they change.

    >>> chart = sheet.charts.add("column", table["A1:C5"], title="Sales")
    >>> chart.value_axis.title = "EUR"
    >>> chart.series[0].fill = "teal"
    """

    __slots__ = ()

    @property
    def _chart(self) -> Any:
        return self._record.chart

    def _edit_chart(self) -> Any:
        return self._edit().chart

    def _settings(self) -> Settings:
        def references(edit: int | None) -> tuple[Any, Any]:
            chart = self._edit_chart() if edit is not None else self._chart
            return chart.style, chart.settings

        return Settings(
            self._store,
            self._context.styles,
            ("ChartStyle", "ChartSettings"),
            references,
            SCOPES.get(base_kind(self.kind), ("any",)),
        )

    # -- kind and data ------------------------------------------------------------

    @property
    def kind(self) -> str:
        """Kind of chart, such as ``column``, ``line`` or ``pie_3d``. Assign another to convert it."""
        return KIND_NAMES.get(self._chart.kind, "column")

    @kind.setter
    def kind(self, kind: ChartKind) -> None:
        self._edit_chart().kind = number_of(kind)

    @property
    def series_in(self) -> SeriesIn:
        """Whether each column or each row of the table is a series."""
        return "rows" if self._sources.formulas.series_direction == 1 else "columns"

    @property
    def data(self) -> list[CellRange]:
        """The cells of each series, without headers."""
        from ..tables.cells import CellRange

        found = []
        for formula in self._sources.formulas.values:
            place = area_of(formula, 1, 1)
            table = None if place is None else self.sheet.document._table_of(place[0])
            if table is not None:
                _, area = area_of(formula, table.row_count, table.column_count)  # type: ignore[misc]
                if area.rows == table.row_count:
                    area = area._replace(top=table.header_rows)
                found.append(CellRange(table, area))
        return found

    def set_data(self, data: CellRange, series_in: SeriesIn | None = None) -> None:
        """Show another block of cells, headers included."""
        fill_chart(self.sheet, self._id, data, series_in or self.series_in)

    @property
    def categories(self) -> list[str]:
        """Labels of the category axis, as last calculated."""
        return list(self._chart.data.category_names)

    @property
    def _sources(self) -> Any:
        return self._store[self._chart.formulas]

    @property
    def _owner(self) -> Uid:
        return uid_of(self._sources.uuid)

    # -- parts --------------------------------------------------------------------

    @property
    def series(self) -> list[Series]:
        return [Series(self, index) for index in range(len(self._chart.data.series))]

    @property
    def value_axis(self) -> Axis:
        return Axis(self, "value", 0)

    @property
    def second_value_axis(self) -> Axis:
        """The right axis of mixed and two-axis charts."""
        return Axis(self, "value", 1)

    @property
    def category_axis(self) -> Axis:
        return Axis(self, "category", 0)

    # -- title and legend ------------------------------------------------------------

    @property
    def title(self) -> str | None:
        """Title above the chart, or None."""
        settings = self._settings()
        return settings.get("title", "") if settings.get("show_title", False) else None

    @title.setter
    def title(self, value: Any) -> None:
        settings = self._settings()
        settings.set("show_title", value is not None)
        if value is not None:
            settings.set("title", str(value))

    @property
    def legend(self) -> bool:
        """Whether the legend shows."""
        return bool(self._settings().get("show_legend", False))

    @legend.setter
    def legend(self, value: bool) -> None:
        if not isinstance(value, bool):
            raise TypeError(f"legend is True or False, not {value!r}; legend_frame says where it is")
        self._settings().set("show_legend", value)

    @property
    def legend_frame(self) -> tuple[float, float, float, float]:
        """Place and size of the legend, from the corner of the chart: (left, top, width, height)."""
        frame, (width, height) = self._chart.area, self.size
        return frame.position.x + width / 2, frame.position.y + height / 2, frame.size.width, frame.size.height

    @legend_frame.setter
    def legend_frame(self, value: tuple[float, float, float, float]) -> None:
        frame, (width, height) = self._edit_chart().area, self.size
        left, top, frame.size.width, frame.size.height = value
        frame.position.x, frame.position.y = left - width / 2, top - height / 2

    def set_font(self, **parts: Any) -> None:
        """Change the look of all text in the chart: ``chart.set_font(size=9, color="gray")``."""
        styles = self._context.styles
        values = dict(Style.of(parts).items())
        for reference in self._edit_chart().paragraph_styles:
            reference.id = styles.variation(reference.id, values)

    # -- look -----------------------------------------------------------------------

    def _number(self, name: str, default: float = 0.0) -> float:
        settings = self._settings()
        return round(settings.get(name, default), 4) if settings.has(name) else default

    @property
    def column_gap(self) -> float:
        """Gap between the columns or bars of one category, in percent of their width."""
        return self._number("column_gap")

    @column_gap.setter
    def column_gap(self, percent: float) -> None:
        self._settings().set("column_gap", percent)

    @property
    def category_gap(self) -> float:
        """Gap between categories, in percent of a column's width."""
        return self._number("category_gap")

    @category_gap.setter
    def category_gap(self, percent: float) -> None:
        self._settings().set("category_gap", percent)

    @property
    def corner_radius(self) -> float:
        """Rounding of columns and bars, from 0 to 1."""
        return self._number("column_corner_radius")

    @corner_radius.setter
    def corner_radius(self, value: float) -> None:
        self._settings().set("column_corner_radius", value)

    @property
    def start_angle(self) -> float:
        """Where the first slice of a pie or the first spoke of a radar begins, in degrees."""
        return self._number("radar_start_angle" if self.kind == "radar" else "pie_start_angle")

    @start_angle.setter
    def start_angle(self, degrees: float) -> None:
        self._settings().set("radar_start_angle" if self.kind == "radar" else "pie_start_angle", degrees)

    @property
    def hole_size(self) -> float:
        """Size of the hole of a donut, from 0 to 1."""
        return self._number("donut_hole_size", 0.5)

    @hole_size.setter
    def hole_size(self, value: float) -> None:
        self._settings().set("donut_hole_size", value)

    @property
    def background(self) -> Fill | None:
        """Fill behind the plot."""
        fill = self._settings().get("background")
        return None if fill is None else fill_from_record(fill, self._store)

    @background.setter
    def background(self, value: FillLike) -> None:
        self._settings().set("background", fill_to_record(parse_fill(value), self._store))
        self._settings().set("field_15", 1.0)

    @property
    def border(self) -> Stroke | None:
        """Line around the plot, or None."""
        settings = self._settings()
        if not settings.get("show_border", False):
            return None
        stroke = settings.get("border")
        return Stroke() if stroke is None else Stroke.from_record(stroke)

    @border.setter
    def border(self, value: StrokeLike | None) -> None:
        settings = self._settings()
        settings.set("show_border", value is not None)
        if value is not None:
            settings.set("border", Stroke.parse(value).to_record())

    @property
    def shows_hidden_cells(self) -> bool:
        return not self._settings().get("skip_hidden_cells", True)

    @shows_hidden_cells.setter
    def shows_hidden_cells(self, value: bool) -> None:
        self._settings().set("skip_hidden_cells", not value)

    @property
    def total_labels(self) -> bool:
        """Show the sum of each stack."""
        return bool(self._settings().get("total_labels", False))

    @total_labels.setter
    def total_labels(self, value: bool) -> None:
        self._settings().set("total_labels", value)

    @property
    def rotation_3d(self) -> tuple[float, float]:
        """Tilt and turn of a 3D chart, in degrees."""
        vector = self._settings().get("rotation_3d")
        return (vector.x, vector.y) if vector is not None else (15.0, -15.0)

    @rotation_3d.setter
    def rotation_3d(self, value: tuple[float, float]) -> None:
        vector = new("Vector", x=value[0], y=value[1], z=0.0, w=0.0)
        self._settings().set("rotation_3d", vector)

    @property
    def depth_3d(self) -> float:
        """Depth of a 3D chart; 1 is the usual one."""
        vector = self._settings().get("{}_scale_3d")
        return round(vector.z, 4) if vector is not None else 1.0

    @depth_3d.setter
    def depth_3d(self, value: float) -> None:
        settings = self._settings()
        vector = new("Vector", x=1.0, y=1.0, z=value, w=value)
        old = settings.get("{}_scale_3d")
        if old is not None:
            vector.x, vector.y = old.x, old.y
        settings.set("{}_scale_3d", vector)

    @property
    def style_preset(self) -> int | None:
        """Number of the chart style in the Format panel, from 0."""
        presets, current = self._context.chart_presets, self._chart.preset.id
        return presets.index(current) if current in presets else None

    @style_preset.setter
    def style_preset(self, number: int) -> None:
        apply_preset(self._context, self._edit_chart(), number)

    # -- reference lines -------------------------------------------------------------

    def add_reference_line(
        self,
        value: float | Statistic,
        *,
        label: str | None = None,
        show_value: bool = True,
        stroke: StrokeLike | None = None,
        axis: Literal["value", "second_value"] = "value",
    ) -> None:
        """Draw a line across the chart at a value, or at a statistic of the data."""
        add_reference_line(self, value, label, show_value, stroke, int(axis == "second_value"))

    @property
    def reference_lines(self) -> list[ReferenceLine]:
        return read_reference_lines(self)

    def _forget(self) -> None:
        """Clean up what lies outside the chart. Called before the chart is deleted."""
        self._context.engine.remove_chart(self._owner)

    def __repr__(self) -> str:
        return f"<Chart {self.kind}: {self.title or 'untitled'}>"
