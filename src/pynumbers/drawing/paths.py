"""Outlines of shapes, and conversion from SVG path text."""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Sequence
from typing import Any

from ..core.schema import new

Point = tuple[float, float]
Segment = tuple[str, Sequence[Point]]
"""``("M", [p])``, ``("L", [p])``, ``("Q", [c, p])``, ``("C", [c1, c2, p])`` or ``("Z", [])``."""

_ELEMENTS = {"M": 1, "L": 2, "Q": 3, "C": 4, "Z": 5}
_LETTERS = {number: letter for letter, number in _ELEMENTS.items()}
_KAPPA = 0.5522847498


def path_record(segments: Sequence[Segment]) -> Any:
    path = new("Path")
    for letter, points in segments:
        path.steps.add(kind=_ELEMENTS[letter], points=[{"x": x, "y": y} for x, y in points])
    return path


def bezier(segments: Sequence[Segment], width: float, height: float) -> Any:
    source = new("ShapePath", flipped_horizontally=False, flipped_vertically=False)
    source.path_shape.size.width = width
    source.path_shape.size.height = height
    source.path_shape.path.CopyFrom(path_record(segments))
    return source


def polygon(points: Sequence[Point], width: float, height: float) -> Any:
    """Return a closed shape. ``points`` are fractions of the width and height."""
    scaled = [(x * width, y * height) for x, y in points]
    return bezier([("M", scaled[:1]), *(("L", [p]) for p in scaled[1:]), ("Z", [])], width, height)


def rectangle(width: float, height: float) -> Any:
    return polygon([(0, 0), (1, 0), (1, 1), (0, 1)], width or 100, height or 100)


def oval(width: float, height: float) -> Any:
    x, y = width / 2, height / 2
    dx, dy = x * _KAPPA, y * _KAPPA
    return bezier(
        [
            ("M", [(width, y)]),
            ("C", [(width, y + dy), (x + dx, height), (x, height)]),
            ("C", [(x - dx, height), (0, y + dy), (0, y)]),
            ("C", [(0, y - dy), (x - dx, 0), (x, 0)]),
            ("C", [(x + dx, 0), (width, y - dy), (width, y)]),
            ("Z", []),
        ],
        width,
        height,
    )


def _sized(source: Any, width: float, height: float) -> None:
    source.size.width, source.size.height = width, height


def scalar(kind: int, value: float, width: float, height: float) -> Any:
    """Rounded rectangle (0, corner radius), regular polygon (1, sides) or chevron (2)."""
    source = new("ShapePath", flipped_horizontally=False, flipped_vertically=False)
    source.number_shape.kind = kind
    source.number_shape.value = value
    source.number_shape.smooth_corners = kind == 0
    _sized(source.number_shape, width, height)
    return source


def pointed(kind: int, point: Point, width: float, height: float) -> Any:
    """Arrow left (0) or right (1), double arrow (10), star (100) or plus (200)."""
    source = new("ShapePath", flipped_horizontally=False, flipped_vertically=False)
    source.point_shape.kind = kind
    source.point_shape.value.x, source.point_shape.value.y = point
    _sized(source.point_shape, width, height)
    return source


def callout(tail: Point, width: float, height: float, *, corner: float, tail_size: float = 20) -> Any:
    source = new("ShapePath", flipped_horizontally=False, flipped_vertically=False)
    record = source.callout
    record.size.width, record.size.height = width, height
    record.tail_tip.x, record.tail_tip.y = tail
    record.tail_size, record.corner_radius, record.field_5 = tail_size, corner, 0
    return source


_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_COUNTS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def _commands(text: str) -> Iterator[tuple[str, list[float]]]:
    tokens = _TOKEN.findall(text)
    at, letter = 0, ""
    while at < len(tokens):
        if tokens[at].isalpha():
            letter = tokens[at]
            at += 1
        elif not letter or letter in "Zz":
            raise ValueError("path text starts with a number")
        count = _COUNTS[letter.upper()]
        numbers = [float(t) for t in tokens[at : at + count]]
        if len(numbers) < count:
            raise ValueError(f"path command {letter} needs {count} numbers")
        at += count
        yield letter, numbers
        letter = {"M": "L", "m": "l"}.get(letter, letter)


def parse_svg_path(text: str) -> list[Segment]:
    """Convert the ``d`` text of an SVG path to segments with absolute points."""
    segments: list[Segment] = []
    x = y = start_x = start_y = 0.0
    control: tuple[str, Point] | None = None
    for letter, n in _commands(text):
        kind = letter.upper()
        base_x, base_y = (x, y) if letter.islower() else (0.0, 0.0)
        if kind == "Z":
            segments.append(("Z", []))
            x, y, control = start_x, start_y, None
            continue
        if kind == "A":
            end = base_x + n[5], base_y + n[6]
            segments.extend(_arc((x, y), n[0], n[1], n[2], bool(n[3]), bool(n[4]), end))
            (x, y), control = end, None
            continue
        if kind == "H":
            points = [(base_x + n[0], y)]
        elif kind == "V":
            points = [(x, base_y + n[0])]
        else:
            points = [(base_x + n[i], base_y + n[i + 1]) for i in range(0, len(n), 2)]
        if kind in "ST":
            curve = "C" if kind == "S" else "Q"
            mirror = (x, y)
            if control and control[0] == curve:
                mirror = 2 * x - control[1][0], 2 * y - control[1][1]
            points.insert(0, mirror)
            kind = curve
        control = (kind, points[-2]) if kind in "CQ" else None
        x, y = points[-1]
        if kind == "M":
            start_x, start_y = x, y
        segments.append(("L" if kind in "HV" else kind, points))
    if not segments:
        raise ValueError("the path is empty")
    return segments


def _arc(begin: Point, rx: float, ry: float, tilt: float, large: bool, sweep: bool, end: Point) -> Iterator[Segment]:
    """Approximate an SVG arc with cubic curves (SVG 1.1, appendix F.6)."""
    if begin == end:
        return
    if not rx or not ry:
        yield "L", [end]
        return
    phi = math.radians(tilt)
    cos, sin = math.cos(phi), math.sin(phi)
    dx, dy = (begin[0] - end[0]) / 2, (begin[1] - end[1]) / 2
    px, py = cos * dx + sin * dy, -sin * dx + cos * dy
    rx, ry = abs(rx), abs(ry)
    grow = math.sqrt(max(1.0, (px / rx) ** 2 + (py / ry) ** 2))
    rx, ry = rx * grow, ry * grow
    rest = (rx * ry) ** 2 - (rx * py) ** 2 - (ry * px) ** 2
    factor = math.sqrt(max(0.0, rest) / ((rx * py) ** 2 + (ry * px) ** 2)) * (-1 if large == sweep else 1)
    ux, uy = factor * rx * py / ry, -factor * ry * px / rx
    cx = cos * ux - sin * uy + (begin[0] + end[0]) / 2
    cy = sin * ux + cos * uy + (begin[1] + end[1]) / 2
    first = math.atan2((py - uy) / ry, (px - ux) / rx)
    turn = math.atan2((-py - uy) / ry, (-px - ux) / rx) - first
    if sweep and turn < 0:
        turn += 2 * math.pi
    elif not sweep and turn > 0:
        turn -= 2 * math.pi
    parts = max(1, math.ceil(abs(turn) / (math.pi / 2) - 1e-9))
    step = turn / parts
    reach = 4 / 3 * math.tan(step / 4)

    def place(angle: float, out: float) -> Point:
        ax = rx * (math.cos(angle) - out * math.sin(angle))
        ay = ry * (math.sin(angle) + out * math.cos(angle))
        return cx + cos * ax - sin * ay, cy + sin * ax + cos * ay

    for i in range(parts):
        a, b = first + i * step, first + (i + 1) * step
        yield "C", [place(a, reach), place(b, -reach), end if i == parts - 1 else place(b, 0)]


def bounds(segments: Sequence[Segment]) -> tuple[float, float, float, float]:
    """Return the smallest box around an outline: left, top, right and bottom."""
    sides: tuple[list[float], list[float]] = [], []
    at: Point = (0.0, 0.0)
    for letter, points in segments:
        if letter == "Z":
            continue
        for axis, values in enumerate(sides):
            values.append(points[-1][axis])
            if letter in "QC":
                values += _extremes(at[axis], *(point[axis] for point in points))
        at = points[-1]
    return min(sides[0]), min(sides[1]), max(sides[0]), max(sides[1])


def _extremes(*curve: float) -> Iterator[float]:
    """Yield the values of a curve where it turns back on one axis."""
    if len(curve) == 3:
        start, control, end = curve
        curve = start, start + (control - start) * 2 / 3, end + (control - end) * 2 / 3, end
    for t in turning_points(*curve):
        s = 1 - t
        yield s**3 * curve[0] + 3 * s * s * t * curve[1] + 3 * s * t * t * curve[2] + t**3 * curve[3]


def turning_points(p: float, q: float, r: float, e: float) -> list[float]:
    """Return where a cubic curve turns back on one axis, as parts of its way."""
    a, b, c = e - 3 * r + 3 * q - p, 2 * (r - 2 * q + p), q - p
    if abs(a) < 1e-12:
        roots = [-c / b] if b else []
    else:
        square = b * b - 4 * a * c
        roots = [(-b + sign * math.sqrt(square)) / (2 * a) for sign in (1, -1)] if square > 0 else []
    return sorted({t for t in roots if 1e-9 < t < 1 - 1e-9})


def from_svg(text: str) -> tuple[Any, float, float]:
    """Return the path source of an SVG path, moved to the origin, with its width and height."""
    source, (_, _, width, height) = fitted(parse_svg_path(text))
    return source, width, height


def fitted(segments: Sequence[Segment]) -> tuple[Any, tuple[float, float, float, float]]:
    """Return the path source of an outline, moved to the origin, and its left, top, width and height."""
    left, top, right, bottom = bounds(segments)
    moved = [(letter, [(x - left, y - top) for x, y in points]) for letter, points in segments]
    width, height = right - left, bottom - top
    return bezier(moved, width, height), (left, top, width, height)


def segments_of(path: Any) -> list[Segment]:
    return [(_LETTERS[e.kind], [(p.x, p.y) for p in e.points]) for e in path.steps]


_KINDS = {0: "rounded_rectangle", 1: "polygon", 2: "chevron"}
_POINTED = {0: "left_arrow", 1: "right_arrow", 10: "double_arrow", 100: "star", 200: "plus"}


def kind_of(source: Any) -> str:
    """Return the name of a built-in outline."""
    if source.HasField("number_shape"):
        return _KINDS[source.number_shape.kind]
    if source.HasField("point_shape"):
        return _POINTED[source.point_shape.kind]
    return "callout" if source.HasField("callout") else "path"


def resize(source: Any, width: float, height: float) -> None:
    """Fit an outline to a new size."""
    for field, record in source.ListFields():
        if field.name == "callout":
            old = record.size
            if old.width and old.height:
                record.tail_tip.x *= width / old.width
                record.tail_tip.y *= height / old.height
            old.width, old.height = width, height
        elif field.name in ("number_shape", "point_shape"):
            _sized(record, width, height)
        elif field.name == "path_shape":
            old = record.size
            across = width / old.width if old.width else 1.0
            down = height / old.height if old.height else 1.0
            for element in record.path.steps:
                for point in element.points:
                    point.x, point.y = point.x * across, point.y * down
            old.width, old.height = width, height
        elif field.name == "freeform":
            old = record.size
            across = width / old.width if old.width else 1.0
            down = height / old.height if old.height else 1.0
            for part in (record.path,):
                for node in part.nodes:
                    for point in (node.field_1, node.field_2, node.field_3):
                        point.x, point.y = point.x * across, point.y * down
            old.width, old.height = width, height


def to_svg(path: Any) -> str:
    """Return a stored path as SVG path text."""
    return svg_text(segments_of(path))


def svg_text(segments: Sequence[Segment]) -> str:
    return " ".join(letter + " ".join(f"{round(v, 3):g}" for p in points for v in p) for letter, points in segments)
