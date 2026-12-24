"""Shapes, text boxes, lines and connection lines."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal

from ..core.schema import new
from ..graphics import Stroke, StrokeLike
from ..styles import SHAPE_STYLE, TEXT_STYLE, Style, handled
from ..text import RichText
from . import paths
from .base import Drawable, base_record
from .outlines import outline_segments

if TYPE_CHECKING:
    from ..sheet import Sheet

Point = tuple[float, float]
_SHAPE_PARTS = handled(SHAPE_STYLE)
_TEXT_PARTS = handled(TEXT_STYLE) - _SHAPE_PARTS
_SHAPE_TYPE = "Shape"


def _star(width: float, height: float, points: int = 5, depth: float = 0.38) -> Any:
    return paths.pointed(100, (points, depth), width, height)


# Shape name → function of width, height and the shape's own settings that returns its outline.
OUTLINES: dict[str, Callable[..., Any]] = {
    "rectangle": paths.rectangle,
    "rounded_rectangle": lambda w, h, corner=15.0: paths.scalar(0, corner, w, h),
    "oval": paths.oval,
    "triangle": lambda w, h: paths.polygon([(0.5, 0), (1, 1), (0, 1)], w, h),
    "right_triangle": lambda w, h: paths.polygon([(0, 0), (1, 1), (0, 1)], w, h),
    "diamond": lambda w, h: paths.polygon([(0.5, 0), (1, 0.5), (0.5, 1), (0, 0.5)], w, h),
    "polygon": lambda w, h, sides=5: paths.scalar(1, sides, w, h),
    "star": _star,
    "chevron": lambda w, h, depth=0.5: paths.scalar(2, depth, w, h),
    "plus": lambda w, h, thickness=0.33: paths.pointed(200, (thickness * min(w, h),) * 2, w, h),
    "right_arrow": lambda w, h, head=0.4, shaft=0.5: paths.pointed(1, (w * head, shaft / 2), w, h),
    "left_arrow": lambda w, h, head=0.4, shaft=0.5: paths.pointed(0, (w * head, shaft / 2), w, h),
    "double_arrow": lambda w, h, head=0.3, shaft=0.5: paths.pointed(10, (w * head, shaft / 2), w, h),
    "callout": lambda w, h, corner=0.0, tail=None: paths.callout(tail or (w * 0.2, h * 1.4), w, h, corner=corner),
    "speech_bubble": lambda w, h, corner=20.0, tail=None: paths.callout(
        tail or (w * 0.2, h * 1.4), w, h, corner=corner
    ),
}

End = Literal[
    "none",
    "arrow",
    "open_arrow",
    "inverted_arrow",
    "circle",
    "open_circle",
    "square",
    "open_square",
    "diamond",
]
# Line end → (name in the app, outline in line widths, where the line stops, filled).
_ENDS: dict[str, tuple[str, list[paths.Segment], Point, bool]] = {
    "none": ("none", [], (0, 0), False),
    "arrow": ("filled arrow", [("M", [(0, 0)]), ("L", [(6, 0)]), ("L", [(3, 6)]), ("Z", [])], (3, 0.5), True),
    "open_arrow": ("simple arrow", [("M", [(0, 0)]), ("L", [(3, 6)]), ("L", [(6, 0)])], (3, 5), False),
    "inverted_arrow": ("inverted arrow", [("M", [(0, 6)]), ("L", [(3, 0)]), ("L", [(6, 6)])], (3, 1), False),
    "square": (
        "filled square",
        [("M", [(0, 0)]), ("L", [(5, 0)]), ("L", [(5, 5)]), ("L", [(0, 5)]), ("Z", [])],
        (2.5, 0.5),
        True,
    ),
    "diamond": (
        "filled diamond",
        [("M", [(3, 0)]), ("L", [(6, 3)]), ("L", [(3, 6)]), ("L", [(0, 3)]), ("Z", [])],
        (3, 0.5),
        True,
    ),
}
_ENDS["open_square"] = ("open square", _ENDS["square"][1], (2.5, 0), False)
_CIRCLE = [(s[0], list(s[1])) for s in paths.segments_of(paths.oval(5, 5).path_shape.path)]
_ENDS["circle"] = ("filled circle", _CIRCLE, (2.5, 0.5), True)
_ENDS["open_circle"] = ("open circle", _CIRCLE, (2.5, 0), False)
_END_NAMES = {app_name: name for name, (app_name, *_) in _ENDS.items()}


def _line_end(name: str, message: str = "LineMark", field: str = "field_3") -> Any:
    if name not in _ENDS:
        raise ValueError(f"no line end {name!r}; use one of {', '.join(_ENDS)}")
    app_name, outline, stop, filled = _ENDS[name]
    record = new(message, name=app_name, field_2=0, field_4=int(filled))
    record.path.CopyFrom(paths.path_record(outline))
    point = getattr(record, field)
    if message == "LineMark":
        point.x, point.y = stop
    else:
        point.width, point.height = stop
    return record


class Shape(Drawable):
    """A shape, with text inside.

    >>> star = sheet.shapes.add("star", at=(300, 20), size=(90, 90), fill="gold", text="New")
    >>> star.set_style(stroke=Stroke("orange", 2), shadow=Shadow())
    """

    __slots__ = ()

    def _shape(self, record: Any) -> Any:
        """Return the ``PlainShape`` part."""
        while record.DESCRIPTOR.name != "PlainShape":
            record = record.shape
        return record

    # -- text -------------------------------------------------------------------

    @property
    def _storage(self) -> int:
        record = self._record
        return record.text_copy.id or record.text.id

    @property
    def text(self) -> str:
        """The text inside. Assign a text or :class:`RichText`."""
        storage = self._storage
        return self._context.text.plain(storage) if storage in self._store else ""

    @text.setter
    def text(self, value: str | RichText) -> None:
        self._context.text.write(self._storage, value)

    @property
    def rich_text(self) -> RichText:
        storage = self._storage
        return self._context.text.read(storage) if storage in self._store else RichText()

    @property
    def is_text_box(self) -> bool:
        return self._record.is_text_box

    # -- look -------------------------------------------------------------------

    @property
    def style(self) -> Style:
        """Fill, stroke, shadow and the other looks, with those from the document's style."""
        values = self._context.styles.values(self._shape(self._record).style.id)
        return Style(**values)

    def set_style(self, **parts: Any) -> None:
        """Change the given parts of the look. Text parts apply to all the text inside."""
        values = dict(Style.of(parts).items())
        shape = {n: v for n, v in values.items() if n in _SHAPE_PARTS}
        text = {n: v for n, v in values.items() if n in _TEXT_PARTS}
        unknown = values.keys() - shape.keys() - text.keys()
        if unknown:
            raise ValueError(f"shapes have no {', '.join(sorted(unknown))}")
        if shape:
            reference = self._shape(self._edit()).style
            reference.id = self._context.styles.variation(reference.id, shape)
        if text:
            self._context.text.restyle(self._storage, text)

    # -- outline ------------------------------------------------------------------

    @property
    def outline(self) -> str:
        """Outline as SVG path text; for a built-in shape, its name."""
        source = self._shape(self._record).path
        if source.HasField("path_shape"):
            return paths.to_svg(source.path_shape.path)
        return paths.kind_of(source)

    @property
    def path(self) -> str:
        """The outline as SVG path text, also for a built-in shape."""
        return paths.svg_text(outline_segments(self._shape(self._record).path))

    def _outline_on_sheet(self) -> list[paths.Segment]:
        """Return the outline in points on the sheet, turned as the shape is."""
        segments = outline_segments(self._shape(self._record).path)
        (left, top), (width, height) = self.position, self.size
        angle = math.radians(self.rotation)
        across, up = math.cos(angle), math.sin(angle)

        def place(x: float, y: float) -> Point:
            x, y = x - width / 2, y - height / 2
            return left + width / 2 + x * across + y * up, top + height / 2 - x * up + y * across

        return [(letter, [place(*point) for point in points]) for letter, points in segments]

    def _set_outline(self, segments: list[paths.Segment]) -> None:
        """Give the shape an outline in points on the sheet."""
        source, (left, top, width, height) = paths.fitted(segments)
        record = self._edit()
        self._shape(record).path.CopyFrom(source)
        frame = self._base(record).frame
        frame.angle = 0
        frame.position.x, frame.position.y = left, top
        frame.size.width, frame.size.height = width, height

    @property
    def flipped(self) -> tuple[bool, bool]:
        """Whether the shape is mirrored (horizontally, vertically)."""
        source = self._shape(self._record).path
        return source.flipped_horizontally, source.flipped_vertically

    @flipped.setter
    def flipped(self, value: tuple[bool, bool]) -> None:
        source = self._shape(self._edit()).path
        source.flipped_horizontally, source.flipped_vertically = value

    @property
    def size(self) -> tuple[float, float]:
        return Drawable.size.fget(self)  # type: ignore[attr-defined]

    @size.setter
    def size(self, value: tuple[float, float]) -> None:
        Drawable.size.fset(self, value)  # type: ignore[attr-defined]
        paths.resize(self._shape(self._edit()).path, *value)


class Line(Shape):
    """A line or arrow between two points."""

    __slots__ = ()

    @property
    def start(self) -> Point:
        return self._ends()[0]

    @property
    def end(self) -> Point:
        return self._ends()[1]

    def _ends(self) -> tuple[Point, Point]:
        record = self._shape(self._record)
        source = record.path
        bezier = source.path_shape
        if source.HasField("connector"):
            bezier = source.connector.path
        points = [p for _, ps in paths.segments_of(bezier.path) for p in ps] or [(0.0, 0.0), (0.0, 0.0)]
        box = record.placement.frame
        scale_x = box.size.width / bezier.size.width if bezier.size.width else 1.0
        scale_y = box.size.height / bezier.size.height if bezier.size.height else 1.0
        turn = math.radians(-box.angle)
        middle = box.position.x + box.size.width / 2, box.position.y + box.size.height / 2

        def place(point: Point) -> Point:
            x = box.position.x + point[0] * scale_x - middle[0]
            y = box.position.y + point[1] * scale_y - middle[1]
            return (
                round(middle[0] + x * math.cos(turn) - y * math.sin(turn), 3),
                round(middle[1] + x * math.sin(turn) + y * math.cos(turn), 3),
            )

        return place(points[0]), place(points[-1])

    def _set_end(self, field: str, name: str) -> None:
        shape = self._shape(self._edit())
        style = self._context.styles.new_variation(shape.style.id)
        shape.style.id = style
        record = self._store.edit(style)
        getattr(record.base.format, field).CopyFrom(_line_end(name))
        record.base.changed_count += 1

    def _end(self, field: str) -> str:
        identifier = self._shape(self._record).style.id
        while identifier in self._store:
            record = self._store[identifier].base
            if record.format.HasField(field):
                name = getattr(record.format, field).name
                return _END_NAMES.get(name, name)
            identifier = record.info.parent.id
        return "none"

    @property
    def start_mark(self) -> str:
        """Mark at the start: none, arrow, open_arrow, circle, square, diamond …"""
        return self._end("start_mark")

    @start_mark.setter
    def start_mark(self, name: End) -> None:
        self._set_end("start_mark", name)

    @property
    def end_mark(self) -> str:
        """Mark at the end, for example ``"arrow"``."""
        return self._end("end_mark")

    @end_mark.setter
    def end_mark(self, name: End) -> None:
        self._set_end("end_mark", name)


class ConnectionLine(Line):
    """A line that stays attached to two objects when they move."""

    __slots__ = ()

    @property
    def connects(self) -> tuple[Drawable | None, Drawable | None]:
        from .wrapping import wrap

        record = self._record
        found = [wrap(self.sheet, r.id) if r.id in self._store else None for r in (record.first, record.second)]
        return found[0], found[1]


# -- making them -----------------------------------------------------------------------


def make_shape(
    sheet: Sheet,
    outline: Any,
    at: Point,
    size: Point,
    *,
    text: str | RichText = "",
    style: str = "shape-0-shapestyle",
    text_box: bool = False,
) -> int:
    """Build a shape object and return its identifier. It is not on the sheet yet."""
    context = sheet._context
    styles = context.styles
    look = styles.by_identifier(style) or 0
    paragraph = context.store[look].text_layout.paragraph_style.id
    storage = context.text.create(
        text, style=paragraph or styles.by_identifier("paragraph-style-default") or 0, near=sheet._id
    )
    shape = {
        "placement": base_record(at, size),
        "style": {"id": look},
        "path": outline,
        "field_6": 0.0,
    }
    info = new(
        _SHAPE_TYPE,
        shape=shape,
        text={"id": storage},
        text_copy={"id": storage},
        is_text_box=text_box,
    )
    info.shape.placement.parent.id = sheet._id
    return context.store.add(info, near=sheet._id).id


def make_line(sheet: Sheet, start: Point, end: Point, stroke: StrokeLike | None) -> int:
    left, top = min(start[0], end[0]), min(start[1], end[1])
    width, height = abs(end[0] - start[0]), abs(end[1] - start[1])
    local = [(x - left, y - top) for x, y in (start, end)]
    outline = paths.bezier([("M", local[:1]), ("L", local[1:])], width, height)
    identifier = make_shape(sheet, outline, (left, top), (width, height), style="line-0-shapestyle")
    if stroke is not None:
        Line(sheet, identifier).set_style(stroke=Stroke.parse(stroke))
    return identifier


Route = Literal["straight", "curved", "corners"]


def make_connection(sheet: Sheet, source: Drawable, target: Drawable, route: Route, gap: float) -> int:
    """Join two objects. The app moves the line again as soon as one of them moves."""
    if source == target:
        raise ValueError("a connection line needs two different objects")
    start, end = _edge(source, target), _edge(target, source)
    middle = (start[0] + end[0]) / 2, (start[1] + end[1]) / 2
    if route == "curved":
        middle = middle[0] + (end[1] - start[1]) / 4, middle[1] - (end[0] - start[0]) / 4
    elif route == "corners":
        middle = end[0], start[1]
    elif route != "straight":
        raise ValueError("route must be straight, curved or corners")
    points = [start, middle, end]
    left, top = min(p[0] for p in points), min(p[1] for p in points)
    width, height = max(p[0] for p in points) - left, max(p[1] for p in points) - top
    local = [(x - left, y - top) for x, y in points]
    source_path = new("ShapePath", flipped_horizontally=False, flipped_vertically=False)
    connection = source_path.connector
    connection.has_corners = int(route == "corners")
    connection.field_3 = connection.field_4 = gap
    connection.path.size.width, connection.path.size.height = width, height
    connection.path.path.CopyFrom(paths.path_record([("M", local[:1]), ("L", local[1:2]), ("L", local[2:])]))
    look = sheet._context.styles.by_identifier("line-0-shapestyle") or 0
    info = new(
        "Connector",
        shape={
            "placement": base_record((left, top), (width, height)),
            "style": {"id": look},
            "path": source_path,
            "field_6": 0.0,
        },
        first={"id": source._id},
        second={"id": target._id},
    )
    info.shape.placement.parent.id = sheet._id
    return sheet._store.add(info, near=sheet._id).id


def _edge(item: Drawable, toward: Drawable) -> Point:
    """Return where a line from the middle of ``item`` to another object leaves its box."""
    (x, y), (width, height) = item.position, item.size
    (other_x, other_y), (other_width, other_height) = toward.position, toward.size
    middle = x + width / 2, y + height / 2
    dx, dy = other_x + other_width / 2 - middle[0], other_y + other_height / 2 - middle[1]
    reach = [abs(half / step) for half, step in ((width / 2, dx), (height / 2, dy)) if step]
    share = min([*reach, 1.0])
    return middle[0] + dx * share, middle[1] + dy * share
