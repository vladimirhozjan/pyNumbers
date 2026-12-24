"""The outline that the app draws for each kind of shape, as lines and curves.

Built-in shapes are stored as a few numbers. The formulas here were measured in the
PDF export of the app; ``tests/test_app.py`` compares them. Only the tail of a callout
that points past a corner may be a few points wider or narrower than in the app.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from ..errors import UnsupportedError
from .paths import _KAPPA, Point, Segment, oval, segments_of

# Corners of a rounded rectangle, in radii: where the curve begins, its controls and its end.
# The curve is longer (first number) where the side has room for it; three measured cases.
_ROOM = (1.0, 4 / 3, 1.528665)
_CORNERS = (
    (0.88325, 0.7675, 0.0205, 0.6580, 0.0603),
    (1.0720, 0.7690, 0.0110, 0.6413, 0.0700),
    (1.080080, 0.810927, 0.0, 0.631494, 0.0749114),
)
_MIDDLE = (0.372824, 0.169060)


def outline_segments(source: Any) -> list[Segment]:
    """Return the outline of a ``ShapePath`` in its natural size."""
    if source.HasField("number_shape"):
        record = source.number_shape
        width, height = record.size.width, record.size.height
        if record.kind == 0:
            segments = _rounded(width, height, record.value, record.smooth_corners)
        elif record.kind == 1:
            sides = max(3, round(record.value))
            segments = _ring([(1.0, i / sides) for i in range(sides)], width, height)
        else:
            inset = record.value * height
            tips = [(0, 0), (width - inset, 0), (width, height / 2), (width - inset, height), (0, height)]
            segments = _closed([*tips, (inset, height / 2)])
    elif source.HasField("point_shape"):
        record = source.point_shape
        width, height = record.size.width, record.size.height
        segments = _pointed(record.kind, record.value.x, record.value.y, width, height)
    elif source.HasField("callout"):
        record = source.callout
        width, height = record.size.width, record.size.height
        segments = _callout(record, width, height)
    elif source.HasField("freeform"):
        record = source.freeform
        width, height = record.size.width, record.size.height
        segments = _editable(record)
    elif source.HasField("path_shape"):
        record = source.path_shape
        width, height = record.size.width, record.size.height
        segments = segments_of(record.path)
    else:
        raise UnsupportedError("this kind of outline has no path")
    if source.flipped_horizontally or source.flipped_vertically:

        def mirror(x: float, y: float) -> Point:
            return width - x if source.flipped_horizontally else x, height - y if source.flipped_vertically else y

        segments = [(letter, [mirror(*point) for point in points]) for letter, points in segments]
    return segments


def _closed(points: Sequence[Point]) -> list[Segment]:
    return [("M", points[:1]), *(("L", [point]) for point in points[1:]), ("Z", [])]


def _ring(places: Sequence[tuple[float, float]], width: float, height: float) -> list[Segment]:
    """Points around the middle, each at a (part of the radius, part of the turn from the top)."""
    points = []
    for radius, turn in places:
        angle = 2 * math.pi * turn
        points.append((width / 2 * (1 + radius * math.sin(angle)), height / 2 * (1 - radius * math.cos(angle))))
    return _closed(points)


def _pointed(kind: int, x: float, y: float, width: float, height: float) -> list[Segment]:
    if kind == 100:
        count = max(3, round(x))
        return _ring([(y if i % 2 else 1.0, i / (2 * count)) for i in range(2 * count)], width, height)
    if kind == 200:
        left, right = (width - x) / 2, (width + x) / 2
        top, bottom = (height - y) / 2, (height + y) / 2
        upper = [(left, 0), (right, 0), (right, top), (width, top), (width, bottom), (right, bottom)]
        return _closed([*upper, (right, height), (left, height), (left, bottom), (0, bottom), (0, top), (left, top)])
    inset, middle = y * height, height / 2
    if kind == 10:
        head = [(x, inset), (x, 0), (0, middle), (x, height), (x, height - inset)]
        return _closed([*head, *((width - px, py) for px, py in reversed(head))])
    arrow = [(x, inset), (x, 0), (0, middle), (x, height), (x, height - inset), (width, height - inset), (width, inset)]
    return _closed(arrow if kind == 0 else [(width - px, py) for px, py in arrow])


def _rounded(width: float, height: float, radius: float, smooth: bool) -> list[Segment]:
    radius = min(radius, width / 2, height / 2)
    if radius <= 0:
        return _closed([(0, 0), (width, 0), (width, height), (0, height)])

    def side(length: float) -> list[Point]:
        """Begin, two controls and end of a corner's part along a side: (along, inward)."""
        if not smooth:
            return []
        room = min(_ROOM[-1], length / 2 / radius)
        weights = [
            math.prod((room - other) / (at - other) for other in _ROOM if other != at) for at in _ROOM
        ]  # A parabola through the measured cases.
        first, second, rise, end, last = (
            sum(weight * case[i] for weight, case in zip(weights, _CORNERS, strict=True)) for i in range(5)
        )
        return [(u * radius, v * radius) for u, v in ((room, 0), (first, 0), (second, rise), (end, last))]

    across, down = side(width), side(height)
    if smooth:
        inner = [(_MIDDLE[0] * radius, _MIDDLE[1] * radius), (_MIDDLE[1] * radius, _MIDDLE[0] * radius)]
        # One corner, from its end on the upper side to its end on the left side.
        corner = [across[0], *across[1:], *inner, *((v, u) for u, v in reversed(down))]
    else:
        near = radius * (1 - _KAPPA)
        corner = [(radius, 0), (near, 0), (0, near), (0, radius)]
    back = corner[::-1]
    turns = [
        [(width - x, y) for x, y in corner],
        [(width - x, height - y) for x, y in back],
        [(x, height - y) for x, y in corner],
        back,
    ]
    segments: list[Segment] = [("M", [back[-1]])]
    for points in turns:
        segments.append(("L", [points[0]]))
        segments += [("C", points[i : i + 3]) for i in range(1, len(points), 3)]
    return [*segments, ("Z", [])]


def _callout(record: Any, width: float, height: float) -> list[Segment]:
    from .combine import combine

    radius = min(record.corner_radius, width / 2, height / 2)
    is_oval = record.corner_radius > radius
    body = segments_of(oval(width, height).path_shape.path) if is_oval else _rounded(width, height, radius, False)
    tip = record.tail_tip.x, record.tail_tip.y
    root = min(max(tip[0], radius), width - radius), min(max(tip[1], radius), height - radius)
    away = math.dist(tip, root)
    if away <= radius or (0 <= tip[0] <= width and 0 <= tip[1] <= height):
        return body
    along = (root[0] - tip[0]) / away, (root[1] - tip[1]) / away
    half = record.tail_size * away / (away - radius)
    if tip[0] == root[0]:
        half = min(half, max(5.0, 0.9 * min(tip[0], width - tip[0])))
    elif tip[1] == root[1]:
        half = min(half, max(5.0, 0.9 * min(tip[1], height - tip[1])))
    sides = [(root[0] + sign * half * along[1], root[1] - sign * half * along[0]) for sign in (1, -1)]
    first, second = (_entry(tip, side, width, height) or root for side in sides)
    return combine("unite", [body, _closed([tip, first, (width / 2, height / 2), second])])


def _entry(tip: Point, through: Point, width: float, height: float) -> Point | None:
    """Return a point just inside the box where the ray from ``tip`` enters it."""
    dx, dy = through[0] - tip[0], through[1] - tip[1]
    first, last = 0.0, math.inf
    for start, step, size in ((tip[0], dx, width), (tip[1], dy, height)):
        if step:
            a, b = sorted((-start / step, (size - start) / step))
            first, last = max(first, a), min(last, b)
        elif not 0 <= start <= size:
            return None
    if first >= last:
        return None
    inner = first + (last - first) * 0.3  # Past a rounded corner.
    return tip[0] + dx * inner, tip[1] + dy * inner


def _editable(record: Any) -> list[Segment]:
    segments: list[Segment] = []
    for part in (record.path,):
        nodes = [
            tuple((point.x, point.y) for point in (node.field_1, node.field_2, node.field_3)) for node in part.nodes
        ]
        if not nodes:
            continue
        segments.append(("M", [nodes[0][1]]))
        followers = nodes[1:] + nodes[:1] if part.closed else nodes[1:]
        segments += [("C", [a[2], b[0], b[1]]) for a, b in zip(nodes, followers, strict=False)]
        if part.closed:
            segments.append(("Z", []))
    return segments
