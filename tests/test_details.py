"""Settings that few documents use: each must survive a save."""

import datetime as dt

import pytest
from conftest import png

import pynumbers as pn
from pynumbers.drawing.shapes import OUTLINES


@pytest.mark.parametrize("kind", OUTLINES)
def test_resized_outline(sheet, again, kind):
    shape = sheet.shapes.add(kind, size=(80, 60))
    before = shape.path
    shape.size = (160, 120)
    read = again().shapes[0]
    assert read.size == (160, 120)
    assert before.startswith("M")
    assert read.path.startswith("M")


@pytest.mark.parametrize("other", OUTLINES)
def test_combined_outline(sheet, again, other):
    first = sheet.shapes.add("rectangle", at=(0, 0), size=(100, 100))
    second = sheet.shapes.add(other, at=(50, 50), size=(100, 100))
    sheet.shapes.combine("unite", first, second)
    assert len(again().shapes) == 1


def test_drop_cap(sheet, again):
    cap = pn.DropCap(lines=4, raised=1, characters=2, padding=3.0)
    sheet.text_boxes.add(pn.RichText().paragraph("Once upon a time", drop_cap=cap), size=(200, 200))
    assert again().text_boxes[0].rich_text.paragraphs[-1].drop_cap == cap


def test_fields_and_comments(sheet, again):
    text = pn.RichText().add("today", field="date").add("1", field="page_number")
    text.add("9", field="page_count").add("note", comment="Look")
    sheet.text_boxes.add(text, size=(200, 200))
    read = again().text_boxes[0].rich_text.paragraphs[0].runs
    assert [run.field for run in read] == ["date", "page_number", "page_count", None]
    assert read[3].comment.text == "Look"


@pytest.mark.parametrize("kind", ["drop", "contact", "curved"])
def test_shadow(sheet, again, kind):
    sheet.shapes.add("oval", shadow=pn.Shadow(kind=kind))
    assert again().shapes[0].style.shadow.kind == kind


def test_strokes(sheet, again):
    sheet.shapes.add("oval", stroke=pn.Stroke("red", 5, brush="Chalk2"))
    sheet.shapes.add("rectangle", stroke=pn.Stroke(frame="Formal Shadow", frame_scale=0.5))
    first, second = again().shapes
    assert first.style.stroke.brush == "Chalk2"
    assert (second.style.stroke.frame, second.style.stroke.frame_scale) == ("Formal Shadow", 0.5)


@pytest.mark.parametrize("fit", ["original", "stretch", "tile", "fill", "fit"])
def test_image_fill(sheet, again, fit):
    sheet.shapes.add("rectangle", fill=pn.ImageFill(png(4, 4), fit=fit, tint="red"))
    fill = again().shapes[0].style.fill
    assert (fill.image, fill.fit, fill.tint) == (png(4, 4), fit, pn.Color.parse("red"))


def test_menu_items(sheet, again):
    items = ("a", 2, 2.5, True, dt.datetime(2026, 1, 2))
    for name in ("A", "B"):
        table = sheet.tables.add(name, rows=[["x"], ["a"], ["a"]])
        table["A2"].format = pn.PopUp(items)
        table["A3"].format = pn.PopUp(items)
    assert again().tables["A"]["A3"].format.items == items


def test_error_bars(sheet, again):
    table = sheet.tables.add("T", rows=[["", "s"], ["a", 1], ["b", 2]])
    chart = sheet.charts.add("column", table["A1:B3"])
    chart.series[0].set_error_bars("custom", positive=[1, 2], negative=table["B2:B3"], stroke="red", end="circle")
    assert again().charts[0].series[0].error_bars is not None


def test_media_names(sheet, again):
    sheet.images.add(png(4, 4), name="dot.png")
    assert again().images[0].file_name


def test_groups(sheet, again):
    table = sheet.tables.add("T", rows=[["k", "v"], ["x", 1], ["x", 2], ["y", 5]])
    table.categories.group_by("k")
    read = again().tables["T"]
    assert [group.value for group in read.categories.groups] == ["x", "y"]


@pytest.mark.parametrize("field", ["link", "description", "comment", "title", "caption"])
def test_removed_and_changed_labels(sheet, again, field):
    shape = sheet.shapes.add("oval")
    setattr(shape, field, "one")
    setattr(shape, field, "two")
    read = again().shapes[0]
    assert str(getattr(getattr(read, field), "text", getattr(read, field))) == "two"
    setattr(shape, field, None)
    assert not getattr(again().shapes[0], field)


def test_freehand_drawing(sheet, again):
    drawing = sheet.drawings.add([[(0, 0), (10, 20), (30, 5)]], color="red")
    drawing.size = (60, 40)
    read = again().drawings[0]
    assert (read.size, len(read.strokes), read.opacity) == ((60, 40), 1, 1)


def test_whole_text_look(sheet, again):
    box = sheet.text_boxes.add(pn.RichText("One ").add("two", bold=True))
    box.set_style(bold=False, color="red")
    box.text = "New"
    assert again().text_boxes[0].text == "New"


def test_named_styles(doc, sheet, again):
    doc.add_character_style("Loud", bold=True)
    doc.change_text_style("Body", size=17)
    sheet.text_boxes.add(pn.RichText().add("x", named_style="Loud"))
    parent = again().document
    assert parent.character_styles["Loud"].bold is True
    assert parent.text_styles["Body"].size == 17


def test_line_ends(sheet, again):
    line = sheet.lines.add((0, 0), (50, 50), start_mark="circle", end_mark="arrow", stroke="red")
    first, second = sheet.shapes.add("oval", at=(0, 0)), sheet.shapes.add("oval", at=(200, 200))
    sheet.lines.connect(first, second)
    read = again().lines
    assert (read[0].start_mark, read[0].end_mark, read[0].end) == ("circle", "arrow", line.end)
    assert read[1].start != read[1].end


def test_custom_formats(sheet, again):
    formats = [
        pn.CustomNumber("Weight", "#,##0.0 'kg'", (("<", 0, "'minus '0"),)),
        pn.CustomText("Mail", "mailto:{}"),
        pn.CustomDate("Day", "yyyy"),
    ]
    table = sheet.tables.add("T", rows=[["h"], [5], ["a"], [dt.datetime(2026, 1, 1)]])
    for row, form in enumerate(formats, 2):
        table[f"A{row}"].format = form
    read = again().tables["T"]
    assert [read[f"A{row}"].format for row in (2, 3, 4)] == formats


@pytest.mark.parametrize(
    "formula",
    [
        "MAP(A2:A3,LAMBDA(x,x×2))",
        "LET(a,1,b,a+1,a+b)",
        "LAMBDA(x,y,x+y)(1,2)",
        "SUM(2:3)",
        "SUM(A:B)",
        "+A2",
        "IF(A2,,1)",
        "SUM({1,2;3,4})",
        "A2%",
    ],
)
def test_formula_text(sheet, again, formula):
    table = sheet.tables.add("T", rows=[["a", "b", "c"], [1, 2, None], [3, 4, None]])
    table["C2"].formula = formula if "2:3" not in formula else "1"
    sheet.tables.add("U", rows=[[None], [None]])["A2"].formula = f"T::{formula}" if formula[0] in "A" else formula
    assert again().tables["U"]["A2"].formula


def test_lines_deleted_under_formulas_and_borders(sheet, again):
    table = sheet.tables.add("T", rows=[[f"{r}{c}" for c in range(5)] for r in range(9)])
    other = sheet.tables.add("U", rows=[[None], [None]])
    other["A1"].formula = "COUNTA(T::B2:D7)"
    other["A2"].formula = "T::B4"
    table["B2:D7"].set_border("red", inside="red")
    table["C5:D6"].merge()
    table.rows.delete(3)
    table.rows.insert(2, 2)
    table.columns.delete(2)
    read = again().tables
    assert read["U"]["A1"].formula == "=COUNTA('T'::B2:C8)"
    assert "REF" in read["U"]["A2"].formula


def test_rules_with_cells_and_dates(sheet, again):
    table = sheet.tables.add("T", rows=[["h", "i"], [1, 2], [3, 4]])
    table["A2:A3"].highlight(
        pn.Rule(pn.when.greater_than(table["B2"]), fill="red"),
        pn.Rule(pn.when.greater_than(dt.timedelta(hours=1)), fill="green"),
        pn.Rule(pn.when.greater_than(dt.datetime(2026, 1, 1, 12)), bold=True),
    )
    assert again().tables["T"]["A2"].rules[0].condition.arguments[0].name == "B2"
    rules = again().tables["T"]["A3"].rules
    assert rules[1].condition.arguments[0] == dt.timedelta(hours=1)
    assert rules[2].condition.arguments[0] == dt.datetime(2026, 1, 1, 12)


def test_controls_in_empty_cells(sheet, again):
    table = sheet.tables.add("T", rows=[["h"], [None], [None], [None], [None]])
    table["A2"].format, table["A3"].format = pn.Slider(2, 9), pn.Checkbox()
    table["A4"].format, table["A5"].format = pn.Rating(), pn.Stepper(3, 9)
    read = again().tables["T"]
    assert [read[f"A{n}"].value for n in (2, 3, 5)] == [2, False, 3]


def test_gridlines_and_guides(sheet, again):
    table = sheet.tables.add("T", rows=[["h"], [1]])
    table.gridlines(horizontal=pn.Stroke("red", 2), vertical=False, header_rows=True)
    table.title, table.header_rows = "Shown", 1
    table.columns[0].hidden = True
    sheet.horizontal_guides, sheet.vertical_guides = [10, 20], [30]
    read = again()
    assert (read.horizontal_guides, read.vertical_guides) == ([10, 20], [30])
    assert read.tables[0].columns[0].hidden


@pytest.mark.parametrize(
    "kind", ["column", "stacked_area", "line", "scatter", "bubble", "mixed", "pie", "donut", "radar"]
)
def test_chart_looks(sheet, again, kind):
    table = sheet.tables.add("T", rows=[["", "s", "t"], ["a", 1, 4], ["b", 2, 5]])
    chart = sheet.charts.add(kind, table["A1:C3"], series_in="columns")
    chart.set_font(size=9, color="gray")
    chart.style_preset = 2
    series = chart.series[0]
    series.stroke, series.shadow = pn.Stroke("blue", 3), pn.Shadow()
    if kind not in ("line", "scatter", "mixed", "radar"):
        series.fill = "red"
    chart.set_data(table["A1:B3"])
    read = again().charts[0]
    assert read.style_preset == 2
    assert read.series[0].stroke.color == pn.Color.parse("blue")
    assert repr(read)
    assert read.series_in == "columns"


def test_chart_lines(sheet, again):
    table = sheet.tables.add("T", rows=[["", "s"], ["a", 1], ["b", 2]])
    chart = sheet.charts.add("column", table["A1:B3"])
    chart.series[0].set_trend_line("linear", stroke="red")
    chart.series[0].set_error_bars("fixed", 2)
    chart.series[0].remove_error_bars()
    chart.add_reference_line("average", stroke="green")
    chart.value_axis.format = pn.Number(decimals=1)
    chart.value_axis.format = None
    assert again().charts[0].series[0].error_bars is None


@pytest.mark.parametrize("kind", ["column_3d", "pie_3d", "area_3d", "line_3d"])
def test_chart_in_three_dimensions(sheet, again, kind):
    table = sheet.tables.add("T", rows=[["", "s"], ["a", 1], ["b", 2]])
    chart = sheet.charts.add(kind, table["A1:B3"])
    chart.depth_3d = 2
    chart.series[0].fill = "red"
    assert again().charts[0].depth_3d == 2


def test_names_of_headers():
    document = pn.Document()
    table = document.sheets[0].tables.add("Prices", [["Item", "Unit Price"], ["Pen", 5]], header_columns=1)
    table["B2"].value = '=INDIRECT("Prices::Unit Price Pen")'
    store = pn.Document(document.to_bytes())._store
    names = store[store[store.find("Calculation")[0]].header_names]
    assert {"item", "unit", "price", "pen"} <= {entry.name for entry in store[names.page].names}
