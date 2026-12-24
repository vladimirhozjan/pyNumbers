"""Combines outlines: unite, subtract, intersect and exclude, with curves kept as curves.

All outlines are cut where they meet. A piece belongs to the result when one side of it
is inside the result and the other is not. This also covers sides that lie on each other.
"""

from __future__ import annotations

import itertools
import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from typing import Literal

from .paths import Point, Segment, turning_points

Operation = Literal["unite", "subtract", "intersect", "exclude"]
Piece = tuple[Point, ...]
"""A line (2 points) or a cubic curve (4 points)."""

_INSIDE: dict[str, Callable[[list[bool]], bool]] = {
    "unite": any,
    "subtract": lambda inside: inside[0] and not any(inside[1:]),
    "intersect": all,
    "exclude": lambda inside: sum(inside) % 2 == 1,
}
OPERATIONS = tuple(_INSIDE)
_CHORDS = 24


def combine(operation: str, outlines: Sequence[Sequence[Segment]]) -> list[Segment]:
    """Return the outline of the result; empty if nothing is left."""
    if operation not in _INSIDE:
        raise ValueError(f"no operation {operation!r}; use one of {', '.join(OPERATIONS)}")
    shapes = [pieces_of(outline) for outline in outlines]
    every = [point for shape in shapes for piece in shape for point in piece]
    if not every:
        return []
    size = max(max(x for x, _ in every) - min(x for x, _ in every), max(y for _, y in every) - min(y for _, y in every))
    near = size * 1e-7
    areas = [_Area(shape) for shape in shapes]
    test = _INSIDE[operation]

    def inside(x: float, y: float) -> bool:
        return test([area.contains(x, y) for area in areas])

    kept = []
    for piece in _distinct(_cut([piece for shape in shapes for piece in shape], near), near * 10):
        x, y = _at(piece, 0.5)
        dx, dy = _slope(piece, 0.5)
        length = math.hypot(dx, dy)
        if not length:
            continue
        # One step off the piece to each side. The step is odd so as not to follow other lines.
        dx, dy = dx / length * size * 1.7e-5, dy / length * size * 1.7e-5
        left, right = inside(x - dy, y + dx), inside(x + dy, y - dx)
        if left != right:
            kept.append(piece if left else piece[::-1])
    return _join(kept, near * 20)


def pieces_of(outline: Iterable[Segment]) -> list[Piece]:
    """Split an outline into lines and cubic curves. Open parts are closed, as for a fill."""
    pieces: list[Piece] = []
    start = at = (0.0, 0.0)

    def line(to: Point) -> None:
        if to != at:
            pieces.append((at, to))

    for letter, points in outline:
        if letter == "M":
            line(start)
            start = at = points[0]
        elif letter == "L":
            line(points[0])
            at = points[0]
        elif letter == "Q":
            (cx, cy), end = points
            first = at[0] + (cx - at[0]) * 2 / 3, at[1] + (cy - at[1]) * 2 / 3
            pieces.append((at, first, (end[0] + (cx - end[0]) * 2 / 3, end[1] + (cy - end[1]) * 2 / 3), end))
            at = end
        elif letter == "C":
            if any(point != at for point in points):
                pieces.append((at, *points))
            at = points[2]
        else:
            line(start)
            at = start
    line(start)
    return pieces


# -- lines and curves ---------------------------------------------------------------


def _at(piece: Piece, t: float) -> Point:
    s = 1 - t
    if len(piece) == 2:
        (ax, ay), (bx, by) = piece
        return ax * s + bx * t, ay * s + by * t
    a, b, c, d = s * s * s, 3 * s * s * t, 3 * s * t * t, t * t * t
    p, q, r, e = piece
    return a * p[0] + b * q[0] + c * r[0] + d * e[0], a * p[1] + b * q[1] + c * r[1] + d * e[1]


def _slope(piece: Piece, t: float) -> Point:
    if len(piece) == 2:
        return piece[1][0] - piece[0][0], piece[1][1] - piece[0][1]
    s = 1 - t
    a, b, c = 3 * s * s, 6 * s * t, 3 * t * t
    p, q, r, e = piece
    return (
        a * (q[0] - p[0]) + b * (r[0] - q[0]) + c * (e[0] - r[0]),
        a * (q[1] - p[1]) + b * (r[1] - q[1]) + c * (e[1] - r[1]),
    )


def _split(piece: Piece, t: float) -> tuple[Piece, Piece]:
    def mix(p: Point, q: Point) -> Point:
        return p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t

    if len(piece) == 2:
        middle = mix(*piece)
        return (piece[0], middle), (middle, piece[1])
    ab, bc, cd = mix(piece[0], piece[1]), mix(piece[1], piece[2]), mix(piece[2], piece[3])
    abc, bcd = mix(ab, bc), mix(bc, cd)
    middle = mix(abc, bcd)
    return (piece[0], ab, abc, middle), (middle, bcd, cd, piece[3])


def _split_all(piece: Piece, places: Iterable[float]) -> list[Piece]:
    parts, done = [], 0.0
    for t in sorted(places):
        first, piece = _split(piece, (t - done) / (1 - done))
        parts.append(first)
        done = t
    return [*parts, piece]


def _box(points: Sequence[Point]) -> tuple[float, float, float, float]:
    xs, ys = [x for x, _ in points], [y for _, y in points]
    return min(xs), min(ys), max(xs), max(ys)


# -- cutting ------------------------------------------------------------------------


def _cut(pieces: list[Piece], near: float) -> list[Piece]:
    """Cut every piece where another one crosses or touches it."""
    boxes = [_box(piece) for piece in pieces]
    cuts: list[list[float]] = [[] for _ in pieces]
    order = sorted(range(len(pieces)), key=lambda i: boxes[i][0])
    active: list[int] = []
    for i in order:
        left, top, _, bottom = boxes[i]
        active = [j for j in active if boxes[j][2] >= left - near]
        for j in active:
            if boxes[j][1] <= bottom + near and boxes[j][3] >= top - near:
                for t, u in _meet(pieces[i], pieces[j], near):
                    cuts[i].append(t)
                    cuts[j].append(u)
        active.append(i)
    found = []
    for piece, places in zip(pieces, cuts, strict=True):
        kept: list[float] = []
        ends = [piece[0], piece[-1]]
        for t in sorted(places):
            place = _at(piece, t)
            if 0 < t < 1 and all(math.dist(place, other) > near * 5 for other in ends):
                kept.append(t)
                ends.append(place)
        found += _split_all(piece, kept)
    return found


def _meet(p: Piece, q: Piece, near: float) -> list[tuple[float, float]]:
    """Return the places (on p, on q) where two pieces meet."""
    found = []
    for t in (0.0, 1.0):
        at = _nearest(q, _at(p, t), near)
        if at is not None:
            found.append((t, at))
        at = _nearest(p, _at(q, t), near)
        if at is not None:
            found.append((at, t))
    if len(p) == len(q) == 2:
        crossing = _cross(*p, *q)
        return [*found, crossing] if crossing else found
    if len(p) == len(q) and p in (q, q[::-1]):
        return found
    ps, qs = _chords(p), _chords(q)
    limits = [_box((b, d)) for _, b, _, d in qs]
    for t0, a, t1, b in ps:
        left, top, right, bottom = _box((a, b))
        for (u0, c, u1, d), box in zip(qs, limits, strict=True):
            if box[0] > right or box[2] < left or box[1] > bottom or box[3] < top:
                continue
            crossing = _cross(a, b, c, d, slack=0.05)
            if crossing:
                start = t0 + (t1 - t0) * crossing[0], u0 + (u1 - u0) * crossing[1]
                exact = _refine(p, q, *start, near)
                if exact:
                    found.append(exact)
    return found


def _chords(piece: Piece) -> list[tuple[float, Point, float, Point]]:
    if len(piece) == 2:
        return [(0.0, piece[0], 1.0, piece[1])]
    points = [(i / _CHORDS, _at(piece, i / _CHORDS)) for i in range(_CHORDS + 1)]
    return [(*a, *b) for a, b in itertools.pairwise(points)]


def _cross(a: Point, b: Point, c: Point, d: Point, slack: float = 0.0) -> tuple[float, float] | None:
    rx, ry, sx, sy = b[0] - a[0], b[1] - a[1], d[0] - c[0], d[1] - c[1]
    area = rx * sy - ry * sx
    if abs(area) <= 1e-12 * (math.hypot(rx, ry) * math.hypot(sx, sy)):
        return None
    t = ((c[0] - a[0]) * sy - (c[1] - a[1]) * sx) / area
    u = ((c[0] - a[0]) * ry - (c[1] - a[1]) * rx) / area
    return (t, u) if -slack <= t <= 1 + slack and -slack <= u <= 1 + slack else None


def _refine(p: Piece, q: Piece, t: float, u: float, near: float) -> tuple[float, float] | None:
    """Newton's method for the crossing of two curves."""
    for _ in range(12):
        (px, py), (qx, qy) = _at(p, t), _at(q, u)
        gap = qx - px, qy - py
        (rx, ry), (sx, sy) = _slope(p, t), _slope(q, u)
        area = rx * sy - ry * sx
        if abs(area) < 1e-14 * (math.hypot(rx, ry) * math.hypot(sx, sy) or 1):
            break
        t += (gap[0] * sy - gap[1] * sx) / area
        u += (gap[0] * ry - gap[1] * rx) / area
        t, u = min(max(t, 0.0), 1.0), min(max(u, 0.0), 1.0)
    return (t, u) if math.dist(_at(p, t), _at(q, u)) <= near else None


def _nearest(piece: Piece, point: Point, near: float) -> float | None:
    """Return where a point lies on a piece, or None if it does not."""
    left, top, right, bottom = _box(piece)
    if not (left - near <= point[0] <= right + near and top - near <= point[1] <= bottom + near):
        return None
    if len(piece) == 2:
        dx, dy = _slope(piece, 0)
        t = ((point[0] - piece[0][0]) * dx + (point[1] - piece[0][1]) * dy) / (dx * dx + dy * dy)
    else:
        t = min((i / _CHORDS for i in range(_CHORDS + 1)), key=lambda t: math.dist(_at(piece, t), point))
        for _ in range(10):
            (x, y), (dx, dy) = _at(piece, t), _slope(piece, t)
            square = dx * dx + dy * dy
            if not square:
                break
            t = min(max(t + ((point[0] - x) * dx + (point[1] - y) * dy) / square, 0.0), 1.0)
    t = min(max(t, 0.0), 1.0)
    return t if math.dist(_at(piece, t), point) <= near else None


def _distinct(pieces: list[Piece], near: float) -> list[Piece]:
    """Leave out pieces that lie on an earlier one."""
    known: dict[tuple[int, int], list[Point]] = defaultdict(list)
    found = []
    cell = near * 4
    for piece in pieces:
        middle = _middle(piece)
        column, row = math.floor(middle[0] / cell), math.floor(middle[1] / cell)
        around = [(column + i, row + j) for i in (-1, 0, 1) for j in (-1, 0, 1)]
        if any(math.dist(middle, other) <= near for place in around for other in known.get(place, ())):
            continue
        known[column, row].append(middle)
        found.append(piece)
    return found


def _middle(piece: Piece) -> Point:
    """Return a point that two pieces share only if they are the same: the mean of a few on the way."""
    points = [_at(piece, t) for t in (0.0, 0.25, 0.5, 0.75, 1.0)]
    return sum(x for x, _ in points) / 5, sum(y for _, y in points) / 5


# -- inside or outside ----------------------------------------------------------------


class _Area:
    """The inside of one outline, by the nonzero rule that the app fills with."""

    def __init__(self, pieces: Iterable[Piece]) -> None:
        self._parts = []
        for piece in pieces:
            turns = turning_points(*(y for _, y in piece)) if len(piece) == 4 else []  # type: ignore[call-arg]
            for part in _split_all(piece, turns):
                low, high = sorted((part[0][1], part[-1][1]))
                if low != high:
                    self._parts.append((low, high, min(x for x, _ in part), part))

    def contains(self, x: float, y: float) -> bool:
        winding = 0
        for low, high, left, part in self._parts:
            if low <= y < high and left <= x:
                begin, end = 0.0, 1.0
                down = part[-1][1] > part[0][1]
                if len(part) == 2:
                    begin = (y - part[0][1]) / (part[1][1] - part[0][1])
                else:
                    for _ in range(50):
                        middle = (begin + end) / 2
                        if (_at(part, middle)[1] <= y) == down:
                            begin = middle
                        else:
                            end = middle
                if _at(part, begin)[0] < x:
                    winding += 1 if down else -1
        return winding != 0


# -- joining ------------------------------------------------------------------------


def _join(pieces: list[Piece], near: float) -> list[Segment]:
    """Chain pieces to closed outlines."""
    cell = near * 4
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    for index, piece in enumerate(pieces):
        grid[math.floor(piece[0][0] / cell), math.floor(piece[0][1] / cell)].append(index)
    unused = set(range(len(pieces)))

    def following(piece: Piece) -> int | None:
        x, y = piece[-1]
        column, row = math.floor(x / cell), math.floor(y / cell)
        candidates = [
            index
            for i in (-1, 0, 1)
            for j in (-1, 0, 1)
            for index in grid.get((column + i, row + j), ())
            if index in unused and math.dist(pieces[index][0], piece[-1]) <= near
        ]
        dx, dy = _slope(piece, 0.999)

        def turn(index: int) -> float:
            ex, ey = _slope(pieces[index], 0.001)
            return math.atan2(dx * ey - dy * ex, dx * ex + dy * ey)

        return max(candidates, key=turn, default=None)

    segments: list[Segment] = []
    for index in range(len(pieces)):
        if index not in unused:
            continue
        chain, at = [], index
        while at is not None:
            unused.discard(at)
            chain.append(pieces[at])
            at = following(pieces[at])  # type: ignore[assignment]
        if math.dist(chain[0][0], chain[-1][-1]) > near:
            continue  # Too thin to be a part of the result.
        segments += _outline(chain)
    return segments


def _outline(chain: list[Piece]) -> list[Segment]:
    merged: list[Piece] = []
    for piece in chain:
        if merged and _continues(merged[-1], piece):
            merged[-1] = merged[-1][0], piece[1]
        else:
            merged.append(piece)
    if len(merged) > 1 and _continues(merged[-1], merged[0]):
        merged[0] = merged.pop()[0], merged[0][1]
    segments: list[Segment] = [("M", [merged[0][0]])]
    for number, piece in enumerate(merged):
        if len(piece) == 4:
            segments.append(("C", list(piece[1:])))
        elif number < len(merged) - 1:
            segments.append(("L", [piece[1]]))
    return [*segments, ("Z", [])]


def _continues(first: Piece, second: Piece) -> bool:
    if len(first) != 2 or len(second) != 2:
        return False
    (ax, ay), (bx, by) = _slope(first, 0), _slope(second, 0)
    return abs(ax * by - ay * bx) <= 1e-9 * math.hypot(ax, ay) * math.hypot(bx, by) and ax * bx + ay * by > 0
