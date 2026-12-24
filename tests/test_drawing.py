from io import BytesIO

import pytest
from conftest import png

import pynumbers as pn
from pynumbers.drawing.media import Adjustments
from pynumbers.drawing.shapes import OUTLINES


@pytest.mark.parametrize("kind", OUTLINES)
def test_shape(sheet, again, kind):
    sheet.shapes.add(kind, at=(10, 20), size=(80, 60), text="Hi", fill="gold", stroke=pn.Stroke("black", 2))
    read = again().shapes[0]
    assert (read.position, read.size, read.text) == ((10, 20), (80, 60), "Hi")
    assert (read.style.fill, read.style.stroke) == (pn.Color.parse("gold"), pn.Stroke("black", 2))


def test_path(sheet, again):
    sheet.shapes.add_path("M0 0 L100 0 L50 80 Z", size=(50, 40))
    assert again().shapes[0].outline.startswith("M")


def test_common_settings(sheet, again):
    shape = sheet.shapes.add("oval")
    shape.position, shape.rotation, shape.locked = (5, 6), 30, True
    shape.link, shape.description, shape.comment = "https://example.com", "A dot", "Look"
    shape.title, shape.caption = "T", "C"
    shape.set_style(shadow=pn.Shadow(), opacity=0.5, reflection=0.4)
    read = again().shapes[0]
    assert (read.position, read.rotation, read.locked) == ((5, 6), 30, True)
    assert (read.link, read.description, read.comment.text) == ("https://example.com", "A dot", "Look")
    assert (read.title, read.caption, read.style.opacity) == ("T", "C", 0.5)


def test_text_box(sheet, again):
    sheet.text_boxes.add(pn.RichText("Hello ").add("box", bold=True))
    read = again().text_boxes[0]
    assert read.text == "Hello box" and read.is_text_box


def test_line(sheet, again):
    sheet.lines.add((0, 0), (100, 50), stroke=pn.Stroke("red", 3), start_mark="circle", end_mark="arrow")
    read = again().lines[0]
    assert (read.start, read.end) == ((0, 0), (100, 50))
    assert (read.start_mark, read.end_mark) == ("circle", "arrow")


@pytest.mark.parametrize("route", ["straight", "curved", "corners"])
def test_connection(sheet, again, route):
    a, b = sheet.shapes.add("oval"), sheet.shapes.add("star", at=(300, 200))
    sheet.lines.connect(a, b, route=route)
    b.position = (400, 200)
    read = again()
    assert read.lines[0].connects == (read.shapes[0], read.shapes[1])


def test_group(sheet, again):
    group = sheet.groups.add(sheet.shapes.add("oval", at=(10, 10)), sheet.shapes.add("star", at=(200, 10)))
    group.position = (50, 60)
    read = again().groups[0]
    assert read.position == (50, 60) and len(read.objects) == 2
    assert len(read.ungroup()) == 2


def test_order(sheet, again):
    first, second = sheet.shapes.add("oval", text="1"), sheet.shapes.add("star", text="2")
    first.bring_to_front()
    assert [s.text for s in again().objects] == ["2", "1"]
    second.delete()
    assert [s.text for s in again().objects] == ["1"]


def test_image(sheet, again):
    image = sheet.images.add(png(40, 30), at=(1, 2), size=(200, 150))
    image.crop(10, 20, 80, 60, shape="oval")
    image.adjustments = Adjustments(exposure=0.5, saturation=-1)
    read = again().images[0]
    assert read.data == png(40, 30) and read.natural_size == (40, 30)
    assert read.mask == (10, 20, 80, 60)
    assert (read.adjustments.exposure, read.adjustments.saturation) == (0.5, -1)
    image.replace(png(9, 9))
    image.uncrop()
    read = again().images[0]
    assert read.data == png(9, 9) and read.mask is None


def test_media(sheet, again):
    movie = sheet.movies.add(b"not really a film", duration=4.0, size=(160, 90))
    movie.loop, movie.volume, movie.trim = "repeat", 0.5, (1, 3)
    sheet.sounds.add(b"beep", duration=1.0)
    sheet.galleries.add([png(), png(9, 9)], captions=["one", "two"], size=(80, 60))
    sheet.web_videos.add("https://www.youtube.com/watch?v=abc", png())
    sheet.equations.add(r"\frac{a}{b}", png())
    sheet.models.add(b"usdz", png())
    sheet.drawings.add([[(0, 0), (40, 40)], [(40, 0), (0, 40)]], color="blue")
    read = again()
    assert read.movies[0].data == b"not really a film"
    assert (read.movies[0].loop, read.movies[0].volume, read.movies[0].trim) == ("repeat", 0.5, (1, 3))
    assert read.sounds[0].data == b"beep"
    assert [p.caption for p in read.galleries[0].pictures] == ["one", "two"]
    assert read.web_videos[0].url.endswith("v=abc")
    assert read.equations[0].source == r"\frac{a}{b}"
    assert read.models[0].data == b"usdz"
    assert len(read.drawings[0].strokes) == 2


def test_instant_alpha(sheet, again):
    from PIL import Image, ImageDraw

    picture = Image.new("RGB", (60, 40), "white")
    draw = ImageDraw.Draw(picture)
    draw.rectangle((10, 10, 39, 29), fill="red")
    draw.rectangle((20, 15, 24, 19), fill="white")
    file = BytesIO()
    picture.save(file, "PNG")
    image = sheet.images.add(file.getvalue())
    assert image.cutout is None
    image.make_transparent((0, 0))
    assert again().images[0].cutout == "M10 10 L40 10 L40 30 L10 30 Z"
    image.make_transparent((0, 0), everywhere=True)
    assert again().images[0].cutout.count("M") == 2
    image.cutout = None
    assert again().images[0].cutout is None
    with pytest.raises(ValueError, match="nothing"):
        image.make_transparent(tolerance=1)


def test_equation_without_picture(sheet, again):
    equation = sheet.equations.add(r"\frac{a}{b} = \sqrt{x}")
    assert equation.data.startswith(b"%PDF")
    assert again().equations[0].source == r"\frac{a}{b} = \sqrt{x}"
    with pytest.raises(pn.UnsupportedError, match="MathML"):
        sheet.equations.add("<math><mi>x</mi></math>")


def test_guides(sheet, again):
    sheet.vertical_guides = [100, 250.5]
    sheet.horizontal_guides = [40]
    assert (again().vertical_guides, again().horizontal_guides) == ([100, 250.5], [40])
    sheet.vertical_guides = []
    assert (again().vertical_guides, again().horizontal_guides) == ([], [40])
