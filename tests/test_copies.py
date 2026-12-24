"""Copies of sheets and of single objects."""

import pytest
from conftest import TEMPLATES, reopen

import pynumbers as pn


def test_sheet(doc, sheet):
    table = sheet.tables.add("Main", [["K", "V"], ["a", 1], ["b", 2]])
    other = sheet.tables.add("O", [["=Main::B2"]], header_rows=0)
    chart = sheet.charts.add("column", table["A1:B3"])
    made = sheet.duplicate()
    assert made.name == "Sheet 1-1"
    assert [s.name for s in doc.sheets] == ["Sheet 1", "Sheet 1-1"]
    # The copy reads its own table, not the first one.
    made.tables["Main"]["B2"] = 50
    read = reopen(doc)
    assert read.sheets[0].tables["Main"]["B2"].value == 1
    assert read.sheets[1].tables["O"]["A1"].formula == "=Main::B2"
    assert read.sheets[1].charts[0].series[0].values[0] == 50
    assert chart.series[0].values[0] == 1
    assert other["A1"].formula == "=Main::B2"
    assert doc.sheets.duplicate(sheet, "More").name == "More"
    with pytest.raises(ValueError, match="already"):
        sheet.duplicate("More")


def test_looks_are_separate(sheet):
    shape = sheet.shapes.add("star", text="one", fill="red")
    copy = shape.duplicate()
    copy.set_style(fill="blue")
    copy.text = "two"
    assert (shape.style.fill, shape.text) == (pn.Color.parse("red"), "one")
    assert (copy.style.fill, copy.text) == (pn.Color.parse("blue"), "two")
    assert copy.position == (shape.position[0] + 12, shape.position[1] + 12)
    sheet.background = "yellow"
    second = sheet.duplicate()
    second.background = "green"
    assert sheet.background == pn.Color.parse("yellow")


def test_objects_to_another_sheet(doc, sheet):
    table = sheet.tables.add("T", [["K", "V"], ["a", 1], ["b", "=B2+1"]])
    table["A2:B2"].merge()
    table["A2"].comment = "note"
    table.categories.group_by("K")
    target = doc.sheets.add("Second")
    group = sheet.groups.add(sheet.shapes.add("oval"), sheet.shapes.add("star"))
    for item in (table, group):
        item.duplicate(to=target)
    read = reopen(doc).sheets["Second"]
    assert read.tables["T"].values == table.values
    assert [area.name for area in read.tables["T"].merges] == ["A2:B2"]
    assert read.tables["T"]["A2"].comment.text == "note"
    assert len(read.groups[0].objects) == 2
    assert table.duplicate().name == "T-1"


def test_pivot(doc, sheet):
    source = sheet.tables.add("S", [["K", "V"], ["a", 1], ["b", 2]])
    sheet.tables.add_pivot("P", source, rows=["K"], values={"V": "sum"})
    made = sheet.duplicate()
    made.tables["S"]["B2"] = 10
    made.tables["P"].pivot.refresh()
    read = reopen(doc)
    assert read.sheets[1].tables["P"].pivot.source.sheet.name == "Sheet 1-1"
    assert read.sheets[1].tables["P"].pivot.result[-1] == ["Grand Total", 12]
    assert read.sheets[0].tables["P"].pivot.result[-1] == ["Grand Total", 3]


@pytest.mark.skipif(not TEMPLATES, reason="needs the templates of the Numbers app")
@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: f"{p.parent.name}-{p.stem}")
def test_every_template(path):
    """The copy equals its original, and nothing of it stays when it is deleted."""

    def content(sheet):
        items = [(type(item).__name__, item.position, item.size, item.title) for item in sheet.objects]
        charts = [(c.kind, [[round(v or 0, 6) for v in s.values] for s in c.series]) for c in sheet.charts]
        # A copied pivot table is refreshed, so it may show newer values.
        tables = [table for table in sheet.tables if not table.pivot]
        formulas = [[cell.formula for row in table.rows for cell in row.cells] for table in tables]
        return items, charts, formulas, [table.values for table in tables]

    doc = pn.Document(path)
    before = len(doc._context.store)
    for sheet in list(doc.sheets):
        sheet.duplicate()
    read = reopen(doc)
    assert [content(sheet) for sheet in read.sheets[::2]] == [content(sheet) for sheet in read.sheets[1::2]]
    for sheet in list(doc.sheets)[1::2]:
        sheet.delete()
    assert len(doc._context.store) == before
