"""Combining shapes, and the shape library of the app."""

import itertools
import random

import pytest
from conftest import TEMPLATES, reopen

import pynumbers as pn
from pynumbers.drawing.combine import OPERATIONS, _at, combine, pieces_of
from pynumbers.drawing.library import library
from pynumbers.drawing.paths import bounds, parse_svg_path


def area(segments):
    total = 0.0
    for piece in pieces_of(segments):
        steps = 1 if len(piece) == 2 else 200
        points = [_at(piece, i / steps) for i in range(steps + 1)]
        total += sum(a[0] * b[1] - a[1] * b[0] for a, b in itertools.pairwise(points)) / 2
    return abs(total)


SQUARE = "M0 0 L10 0 L10 10 L0 10 Z"


@pytest.mark.parametrize(
    ("other", "areas"),
    [
        ("M5 5 L15 5 L15 15 L5 15 Z", (175, 75, 25, 150)),
        ("M10 0 L20 0 L20 10 L10 10 Z", (200, 100, 0, 200)),  # side by side
        (SQUARE, (100, 0, 100, 0)),
        ("M2 2 L2 8 L8 8 L8 2 Z", (100, 64, 36, 64)),  # a hole
        ("M5 0 L10 0 L10 10 L5 10 Z", (100, 50, 50, 50)),  # sides on sides
        ("M20 20 L30 20 L30 30 Z", (150, 100, 0, 150)),
        ("M0 0 L10 10 L0 10 Z", (100, 50, 50, 50)),
    ],
)
def test_areas(other, areas):
    outlines = [parse_svg_path(SQUARE), parse_svg_path(other)]
    found = [area(combine(operation, outlines)) for operation in OPERATIONS]
    assert found == pytest.approx(areas)


def test_simple_result():
    outlines = [parse_svg_path(SQUARE), parse_svg_path("M10 0 L20 0 L20 10 L10 10 Z")]
    corners = [("M", [(0, 0)]), ("L", [(20, 0)]), ("L", [(20, 10)]), ("L", [(0, 10)]), ("Z", [])]
    assert combine("unite", outlines) == corners


def test_shapes(sheet, again):
    star = sheet.shapes.add("star", at=(100, 100), text="Both", fill="gold")
    star.rotation = 45
    oval = sheet.shapes.add("oval", at=(150, 100))
    assert sheet.shapes.combine("unite", star, oval) == star
    read = again()
    assert len(read.shapes) == 1
    assert (read.shapes[0].text, read.shapes[0].style.fill) == ("Both", pn.Color.parse("gold"))
    assert read.shapes[0].size[0] > 140
    assert read.shapes[0].rotation == 0
    with pytest.raises(ValueError, match="nothing is left"):
        sheet.shapes.combine("intersect", star, sheet.shapes.add("plus", at=(400, 400)))
    with pytest.raises(ValueError, match="two shapes"):
        sheet.shapes.combine("unite", star)
    with pytest.raises(ValueError, match="no operation"):
        sheet.shapes.combine("add", star, sheet.shapes[1])
    assert len(sheet.shapes) == 2


@pytest.mark.skipif(not TEMPLATES, reason="needs the Numbers app")
class TestLibrary:
    def test_every_shape(self, doc, sheet):
        names = {name for group in pn.app.shape_library().values() for name in group}
        assert len(names) == len(library()) > 700
        for name in sorted(names):
            sheet.shapes.add_from_library(name, at=(0, 0))
        read = reopen(doc).sheets[0].shapes
        assert all(max(shape.size) == pytest.approx(100) for shape in read)
        assert len(read) == len(names)

    def test_unknown_name(self, sheet):
        with pytest.raises(ValueError, match="did you mean Heart"):
            sheet.shapes.add_from_library("Heart shape")

    def test_combine(self):
        """Areas add up for random pairs of drawings with many curves."""
        pick = random.Random(1)
        drawings = [shape.svg for shape in library().values() if len(shape.svg) < 6000]
        for _ in range(15):
            pair = []
            for drawing, shift in zip(pick.sample(drawings, 2), (0, pick.uniform(-0.4, 0.4)), strict=True):
                segments = parse_svg_path(drawing)
                left, top, right, bottom = bounds(segments)
                size = max(right - left, bottom - top)
                pair.append([(c, [((x - left) / size + shift, (y - top) / size) for x, y in p]) for c, p in segments])
            first, second = (area(combine("unite", [outline])) for outline in pair)
            unite, subtract, intersect, exclude = (area(combine(operation, pair)) for operation in OPERATIONS)
            assert first + second == pytest.approx(unite + intersect, abs=1e-4)
            assert first == pytest.approx(subtract + intersect, abs=1e-4)
            assert exclude == pytest.approx(unite - intersect, abs=1e-4)
