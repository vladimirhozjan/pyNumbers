"""The collections of a sheet: ``sheet.tables``, ``sheet.charts``, ``sheet.images`` and so on.

All work the same way: index them by position or name, go through them, and add to them
with ``.add(...)``. Without ``at=``, a new object goes below everything on the sheet.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from typing import TYPE_CHECKING, Any, ClassVar, Generic, TypeVar

from .charts.chart import Chart
from .charts.data import make_chart
from .charts.kinds import ChartKind, SeriesIn
from .drawing import paths
from .drawing.base import Drawable
from .drawing.combine import Operation, combine
from .drawing.group import Drawing, Group, make_drawing, make_group
from .drawing.library import library_outline
from .drawing.media import (
    Equation,
    FileLike,
    Gallery,
    Image,
    Model3D,
    Movie,
    Sound,
    WebVideo,
    load,
    make_equation,
    make_gallery,
    make_image,
    make_model,
    make_movie,
    make_web_video,
)
from .drawing.shapes import (
    OUTLINES,
    ConnectionLine,
    End,
    Line,
    Route,
    Shape,
    make_connection,
    make_line,
    make_shape,
)
from .graphics import ColorLike, StrokeLike
from .media import movie_size
from .seed import new_table
from .tables.cells import CellRange
from .tables.pivot_build import build
from .tables.pivot_layout import FieldLike, ValuesIn, ValuesLike, make_layout
from .tables.table import Row, Table, table_rows
from .text import RichText

if TYPE_CHECKING:
    from .sheet import Sheet

Point = tuple[float, float]
Item = TypeVar("Item", bound=Drawable)


class Collection(Sequence[Item], Generic[Item]):
    """The objects of one kind on a sheet, by position or name."""

    __slots__ = ("_sheet",)

    kind: ClassVar[type[Drawable]] = Drawable

    def __init__(self, sheet: Sheet) -> None:
        self._sheet = sheet

    def _accepts(self, item: Drawable) -> bool:
        return type(item) is self.kind

    @staticmethod
    def _name(item: Drawable) -> str | None:
        return item.name if isinstance(item, Table) else item.title

    def _items(self) -> list[Item]:
        return [item for item in self._sheet.objects if self._accepts(item)]  # type: ignore[misc]

    def __len__(self) -> int:
        return len(self._items())

    def __iter__(self) -> Iterator[Item]:
        return iter(self._items())

    def __getitem__(self, key: int | str) -> Item:  # type: ignore[override]
        items = self._items()
        if isinstance(key, (int, slice)):
            return items[key]
        for item in items:
            if key == self._name(item):
                return item
        names = ", ".join(repr(self._name(item)) for item in items) or "nothing"
        raise KeyError(f"no {key!r} on this sheet; it has {names}")

    def __contains__(self, key: object) -> bool:
        items = self._items()
        return any(key == self._name(item) for item in items) if isinstance(key, str) else key in items

    def __repr__(self) -> str:
        return repr(self._items())

    def _place(self, at: Point | None) -> Point:
        return at if at is not None else (0.0, self._sheet._bottom())

    def _adopt(self, identifier: int, *, outline: bool = False) -> Any:
        self._sheet._adopt(identifier, outline=outline)
        return self.kind(self._sheet, identifier)


class Tables(Collection[Table]):
    __slots__ = ()

    kind = Table

    def add(
        self,
        name: str | None = None,
        rows: Iterable[Row] = (),
        *,
        size: tuple[int, int] | None = None,
        header_rows: int = 1,
        header_columns: int = 0,
        footer_rows: int = 0,
        at: Point | None = None,
        style_preset: int = 0,
    ) -> Table:
        """Add a table, filled with ``rows``. ``size`` is (rows, columns) if there is no data.

        >>> sheet.tables.add("Costs", [["Item", "Price"], ["Paper", 12.5]])
        >>> sheet.tables.add("Costs", [{"Item": "Paper", "Price": 12.5}])  # the keys become the header
        """
        if name is not None and not isinstance(name, str):
            raise TypeError("the name comes first: tables.add('Costs', rows), or tables.add(rows=rows)")
        block = table_rows(rows)
        height, width = size or ((0, 0) if any(block) else (5, 4))
        height, width = max(height, len(block)), max([width, *map(len, block)])
        if name is None:
            name = self._free_name()
        elif name in self:
            raise ValueError(f"the sheet already has a table named {name!r}")
        table = self._new(name, at)
        table._data.start(height, width)
        if style_preset:
            table.style_preset = style_preset
        table.header_rows, table.header_columns = min(header_rows, height - 1), header_columns
        table.footer_rows = footer_rows
        if block:
            table._data.write_rows(0, 0, block)
        return table

    def add_pivot(
        self,
        name: str | None,
        source: Table,
        *,
        rows: Iterable[FieldLike] = (),
        columns: Iterable[FieldLike] = (),
        values: ValuesLike = (),
        values_in: ValuesIn = "columns",
        total_rows: bool = True,
        total_columns: bool = True,
        at: Point | None = None,
    ) -> Table:
        """Add a pivot table that sums up ``source``.

        >>> sheet.tables.add_pivot("By region", sales, rows=["Region"], columns=[("Date", "month")],
        ...                        values={"Price": "sum"})

        ``rows`` and ``columns`` name columns of the source; ``(column, part)`` groups dates by a
        part of them. ``values`` maps columns to a summary, or to a list of them. Use
        :class:`PivotField` and :class:`PivotValue` for more, such as the order or shares.
        """
        layout = make_layout(
            source,
            rows=rows,
            columns=columns,
            values=values,
            values_in=values_in,
            total_rows=total_rows,
            total_columns=total_columns,
        )
        if name is None:
            name = self._free_name(f"{source.name} Pivot")
        elif name in self:
            raise ValueError(f"the sheet already has a table named {name!r}")
        table = self._new(name, at)
        table._data.start(1, 1)
        self._sheet._context.store.edit(table._id).is_pivot = True
        try:
            build(table._data, source._data, layout)
        except Exception:
            table.delete()
            raise
        return table

    def _new(self, name: str, at: Point | None) -> Table:
        """Put an empty table on the sheet."""
        sheet = self._sheet
        place = self._place(at)
        table = Table(sheet, new_table(sheet._context, sheet._id, name))
        table.position = place
        sheet._adopt(table._id, outline=True)
        return table

    def _free_name(self, first: str = "Table 1") -> str:
        base, number, name = first.removesuffix(" 1"), 1, first
        while name in self:
            number += 1
            name = f"{base} {number}"
        return name


class Charts(Collection[Chart]):
    __slots__ = ()

    kind = Chart

    def add(
        self,
        kind: ChartKind,
        data: CellRange,
        *,
        title: str | None = None,
        series_in: SeriesIn | None = None,
        at: Point | None = None,
        size: Point = (400.0, 300.0),
        **settings: Any,
    ) -> Chart:
        """Add a chart of a block of cells, with its headers.

        >>> sheet.charts.add("column", table["A1:C5"], title="Sales")

        ``series_in`` says whether each "columns" or "rows" line is a series. ``settings`` are
        properties of :class:`Chart`, such as ``legend=False``.
        """
        if not isinstance(data, CellRange):
            raise TypeError(f"a chart needs a block of cells such as table['A1:C5'], not {data!r}")
        identifier = make_chart(self._sheet, kind, data, series_in, self._place(at), size)
        chart = self._adopt(identifier, outline=True)
        chart.title = title
        chart.legend = len(chart.series) > 1
        for name, value in settings.items():
            if not isinstance(getattr(type(chart), name, None), property):
                raise TypeError(f"a chart has no setting {name!r}")
            setattr(chart, name, value)
        return chart


class Shapes(Collection[Shape]):
    __slots__ = ()

    kind = Shape

    def _accepts(self, item: Drawable) -> bool:
        return type(item) is Shape and not item.is_text_box

    def add(
        self,
        kind: str = "rectangle",
        *,
        at: Point | None = None,
        size: Point = (100.0, 100.0),
        text: str | RichText = "",
        outline: dict[str, Any] | None = None,
        **style: Any,
    ) -> Shape:
        """Add a shape.

        >>> sheet.shapes.add("star", at=(300, 20), size=(90, 90), fill="gold", text="New")

        Kinds: rectangle, rounded_rectangle, oval, triangle, right_triangle, diamond, polygon,
        star, chevron, plus, left_arrow, right_arrow, double_arrow, callout and speech_bubble.
        ``outline`` sets their details, such as ``{"corner": 20}``, ``{"sides": 6}`` or
        ``{"points": 8, "depth": 0.5}``. ``style`` holds parts of :class:`Style`.
        """
        if kind not in OUTLINES:
            raise ValueError(f"no shape {kind!r}; use one of {', '.join(OUTLINES)}, or .add_path() with SVG")
        return self._make(OUTLINES[kind](*size, **outline or {}), at, size, text, style)

    def add_path(
        self,
        svg: str,
        *,
        at: Point | None = None,
        size: Point | None = None,
        text: str | RichText = "",
        **style: Any,
    ) -> Shape:
        """Add a shape with your own outline, given as SVG path text: ``"M0 0 L80 0 L40 60 Z"``."""
        source, width, height = paths.from_svg(svg)
        if size is not None:
            width, height = size
            paths.resize(source, width, height)
        return self._make(source, at, (width, height), text, style)

    def add_from_library(
        self,
        name: str,
        *,
        at: Point | None = None,
        size: Point | None = None,
        text: str | RichText = "",
        **style: Any,
    ) -> Shape:
        """Add a shape from the app's shape library, such as ``"Rocket"``.

        ``pynumbers.app.shape_library()`` lists the names. The shapes come from the Numbers
        app on this computer. Without ``size`` the longer side has 100 points.
        """
        source, width, height = library_outline(name)
        if size is None:
            scale = 100 / max(width, height)
            size = width * scale, height * scale
        paths.resize(source, *size)
        return self._make(source, at, size, text, style)

    def combine(self, operation: Operation, first: Shape, *others: Shape) -> Shape:
        """Make one shape of several: "unite", "subtract", "intersect" or "exclude".

        ``first`` becomes the result and keeps its look and text; the others are deleted.
        "subtract" cuts the others out of the first one.
        """
        if not others:
            raise ValueError("combining takes two shapes or more")
        for shape in (first, *others):
            if type(shape) is not Shape or shape.sheet != self._sheet or shape.group is not None:
                raise ValueError("only shapes of this sheet, outside groups, can be combined")
        outline = combine(operation, [shape._outline_on_sheet() for shape in (first, *others)])
        if not outline:
            raise ValueError(f"nothing is left when these shapes {operation}")
        first._set_outline(outline)
        for shape in others:
            shape.delete()
        return first

    def _make(self, outline: Any, at: Point | None, size: Point, text: str | RichText, style: dict[str, Any]) -> Shape:
        shape = self._adopt(make_shape(self._sheet, outline, self._place(at), size, text=text))
        if style:
            shape.set_style(**style)
        return shape


class TextBoxes(Collection[Shape]):
    __slots__ = ()

    kind = Shape

    def _accepts(self, item: Drawable) -> bool:
        return type(item) is Shape and item.is_text_box

    def add(
        self,
        text: str | RichText,
        *,
        at: Point | None = None,
        size: Point = (200.0, 40.0),
        **style: Any,
    ) -> Shape:
        """Add a text box: ``sheet.text_boxes.add("Hello", at=(0, 0), bold=True)``."""
        place = self._place(at)
        made = make_shape(
            self._sheet,
            paths.rectangle(*size),
            place,
            size,
            text=text,
            style="textbox-0-shapestyle",
            text_box=True,
        )
        box = self._adopt(made)
        if style:
            box.set_style(**style)
        return box


class Lines(Collection[Line]):
    __slots__ = ()

    kind = Line

    def _accepts(self, item: Drawable) -> bool:
        return isinstance(item, Line)

    def add(
        self,
        start: Point,
        end: Point,
        *,
        stroke: StrokeLike | None = None,
        start_mark: End = "none",
        end_mark: End = "none",
    ) -> Line:
        """Add a line; ``end_mark="arrow"`` makes it an arrow."""
        return self._finish(self._adopt(make_line(self._sheet, start, end, stroke)), start_mark, end_mark)

    def connect(
        self,
        source: Drawable,
        target: Drawable,
        *,
        route: Route = "straight",
        gap: float = 0.0,
        stroke: StrokeLike | None = None,
        start_mark: End = "none",
        end_mark: End = "none",
    ) -> ConnectionLine:
        """Join two objects with a line that follows them. ``route``: straight, curved or corners."""
        identifier = make_connection(self._sheet, source, target, route, gap)
        self._sheet._adopt(identifier)
        line = ConnectionLine(self._sheet, identifier)
        if stroke is not None:
            line.set_style(stroke=stroke)
        return self._finish(line, start_mark, end_mark)  # type: ignore[return-value]

    @staticmethod
    def _finish(line: Line, start_mark: End, end_mark: End) -> Line:
        if start_mark != "none":
            line.start_mark = start_mark
        if end_mark != "none":
            line.end_mark = end_mark
        return line


class Images(Collection[Image]):
    __slots__ = ()

    kind = Image

    def add(
        self,
        picture: FileLike,
        *,
        at: Point | None = None,
        size: Point | None = None,
        name: str = "image.png",
        **style: Any,
    ) -> Image:
        """Add a picture from a file or bytes. Without ``size`` it keeps its own, up to 600 points."""
        image = self._adopt(make_image(self._sheet, picture, name, self._place(at), size))
        if style:
            image.set_style(**style)
        return image


class Galleries(Collection[Gallery]):
    __slots__ = ()

    kind = Gallery

    def add(
        self,
        pictures: Sequence[FileLike],
        *,
        captions: Sequence[str] = (),
        at: Point | None = None,
        size: Point | None = None,
    ) -> Gallery:
        """Add several pictures that the reader pages through."""
        return self._adopt(make_gallery(self._sheet, pictures, captions, self._place(at), size))


class Movies(Collection[Movie]):
    __slots__ = ()

    kind = Movie

    def add(
        self,
        file: FileLike,
        *,
        poster: FileLike | None = None,
        at: Point | None = None,
        size: Point | None = None,
        duration: float | None = None,
        name: str = "movie.mp4",
    ) -> Movie:
        """Add a video. ``poster`` is the picture to show before it plays."""
        content, name = load(file, name)
        size = size or movie_size(content)
        made = make_movie(
            self._sheet, content, name, self._place(at), size, sound=False, poster=poster, duration=duration
        )
        return self._adopt(made)


class Sounds(Collection[Sound]):
    __slots__ = ()

    kind = Sound

    def add(
        self,
        file: FileLike,
        *,
        at: Point | None = None,
        duration: float | None = None,
        name: str = "sound.m4a",
    ) -> Sound:
        """Add a sound. The app shows it as a play button."""
        made = make_movie(self._sheet, file, name, self._place(at), (0.0, 0.0), sound=True, duration=duration)
        return self._adopt(made)


class WebVideos(Collection[WebVideo]):
    __slots__ = ()

    kind = WebVideo

    def add(self, url: str, poster: FileLike, *, at: Point | None = None, size: Point | None = None) -> WebVideo:
        """Add a YouTube or Vimeo video. ``poster`` is the picture to show before it plays."""
        return self._adopt(make_web_video(self._sheet, url, poster, self._place(at), size))


class Models(Collection[Model3D]):
    __slots__ = ()

    kind = Model3D

    def add(
        self, file: FileLike, picture: FileLike | None = None, *, at: Point | None = None, size: Point | None = None
    ) -> Model3D:
        """Add a 3D object (USDZ). ``picture`` shows it where the object cannot be drawn.

        Without a picture macOS draws one.
        """
        return self._adopt(make_model(self._sheet, file, picture, self._place(at), size))


class Equations(Collection[Equation]):
    __slots__ = ()

    kind = Equation

    def add(
        self, source: str, picture: FileLike | None = None, *, at: Point | None = None, size: Point | None = None
    ) -> Equation:
        """Add an equation: its LaTeX or MathML source, and a picture (PDF or PNG) of it.

        The app draws an equation only when somebody edits it. Without a picture matplotlib
        draws one, for LaTeX.
        """
        return self._adopt(make_equation(self._sheet, source, picture, self._place(at), size))


class Drawings(Collection[Drawing]):
    __slots__ = ()

    kind = Drawing

    def add(self, strokes: Sequence[Sequence[Point]], *, color: ColorLike = "black", width: float = 2.0) -> Drawing:
        """Add a freehand drawing. Each stroke is a list of points on the sheet."""
        return self._adopt(make_drawing(self._sheet, strokes, color, width))


class Groups(Collection[Group]):
    __slots__ = ()

    kind = Group

    def add(self, *items: Drawable) -> Group:
        """Group objects of this sheet."""
        return Group(self._sheet, make_group(self._sheet, items))
