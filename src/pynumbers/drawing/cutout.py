"""Instant Alpha: makes a colour of a picture transparent, by an outline around what stays."""

from __future__ import annotations

from collections import defaultdict
from io import BytesIO

from ..errors import UnsupportedError
from .paths import Point, Segment

# Pictures are searched at this size at most: finer steps cannot be seen at the edge.
_LONGEST_SIDE = 800


def outline_without_colour(content: bytes, at: Point, tolerance: float, everywhere: bool) -> list[Segment]:
    """Return the outline, in pixels, of the picture without the colour at a point.

    Only the connected area goes, or every place with that colour if ``everywhere``.
    """
    width, height, pixels, scale = _pixels(content)
    column, row = int(at[0] / scale), int(at[1] / scale)
    if not (0 <= column < width and 0 <= row < height):
        raise ValueError(f"the picture has no point {at}")
    red, green, blue = pixels[row * width + column]
    limit = tolerance * 255
    alike = bytearray(
        abs(r - red) <= limit and abs(g - green) <= limit and abs(b - blue) <= limit for r, g, b in pixels
    )
    gone = alike if everywhere else _connected(alike, width, height, row * width + column)
    if all(gone):
        raise ValueError("nothing of the picture would be left; use a lower tolerance")
    return [(letter, [(x * scale, y * scale) for x, y in points]) for letter, points in _outline(gone, width, height)]


def _pixels(content: bytes) -> tuple[int, int, list[tuple[int, int, int]], float]:
    try:
        from PIL import Image
    except ImportError:
        raise UnsupportedError(
            "reading the colours of a picture needs Pillow: pip install pynumbers[pictures]"
        ) from None
    picture = Image.open(BytesIO(content))
    scale = max(1.0, max(picture.size) / _LONGEST_SIDE)
    size = max(1, round(picture.width / scale)), max(1, round(picture.height / scale))
    raw = picture.convert("RGB").resize(size).tobytes()
    return *size, list(zip(raw[::3], raw[1::3], raw[2::3], strict=True)), scale


def _connected(alike: bytearray, width: int, height: int, start: int) -> bytearray:
    """Keep only the area around ``start``."""
    found, todo = bytearray(len(alike)), [start]
    found[start] = 1
    while todo:
        place = todo.pop()
        row, column = divmod(place, width)
        for step, is_inside in (
            (-1, column > 0),
            (1, column < width - 1),
            (-width, row > 0),
            (width, row < height - 1),
        ):
            if is_inside and alike[place + step] and not found[place + step]:
                found[place + step] = 1
                todo.append(place + step)
    return found


def _outline(gone: bytearray, width: int, height: int) -> list[Segment]:
    """Walk around the pixels that stay."""

    def stays(column: int, row: int) -> bool:
        return 0 <= column < width and 0 <= row < height and not gone[row * width + column]

    # Each side between a pixel that stays and one that goes, with the first on the right.
    sides: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for row in range(height):
        for column in range(width):
            if stays(column, row):
                corners = (column, row), (column + 1, row), (column + 1, row + 1), (column, row + 1)
                around = (column, row - 1), (column + 1, row), (column, row + 1), (column - 1, row)
                for number, other in enumerate(around):
                    if not stays(*other):
                        sides[corners[number]].append(corners[(number + 1) % 4])
    segments: list[Segment] = []
    while sides:
        start = at = next(iter(sides))
        loop: list[tuple[int, int]] = []
        while True:
            following = sides[at].pop()
            if not sides[at]:
                del sides[at]
            if len(loop) > 1 and _is_straight(loop[-2], loop[-1], at):
                loop[-1] = at
            else:
                loop.append(at)
            at = following
            if at == start:
                break
        if _is_straight(loop[-2], loop[-1], loop[0]):
            loop.pop()
        segments += [("M", [loop[0]]), *(("L", [corner]) for corner in loop[1:]), ("Z", [])]
    return segments


def _is_straight(a: tuple[int, int], b: tuple[int, int], c: tuple[int, int]) -> bool:
    return a[0] == b[0] == c[0] or a[1] == b[1] == c[1]
