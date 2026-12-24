"""Pivot tables: what they show, their settings, and keeping up with the source."""

import datetime as dt

import pytest

import pynumbers as pn
from pynumbers import PivotField, PivotValue

ROWS = [
    ["Region", "Product", "Date", "Units", "Price"],
    ["North", "Ink", dt.datetime(2025, 1, 5), 1, 10],
    ["North", "Pen", dt.datetime(2025, 2, 6), 2, 20],
    ["South", "Ink", dt.datetime(2025, 1, 7), 3, 30],
    ["South", "Ink", dt.datetime(2026, 1, 8), 4, 40],
    ["East", "Pen", dt.datetime(2026, 2, 9), 5, 50],
]


@pytest.fixture
def sales(sheet):
    return sheet.tables.add("Sales", ROWS)


def test_rows(sheet, sales, again):
    table = sheet.tables.add_pivot("P", sales, rows=["Region"], values={"Units": "sum"})
    expected = [["Region", "Units (Sum)"], ["East", 5], ["North", 3], ["South", 7]]
    assert table.values == expected
    assert table.pivot.result == [*expected, ["Grand Total", 15]]
    read = again().tables["P"]
    assert read.is_pivot
    assert read.pivot.result == table.pivot.result
    assert read.pivot.source.name == "Sales"
    assert read.pivot.rows == (PivotField("Region"),)
    assert read.pivot.values == (PivotValue("Units", "sum"),)
    assert sales.pivot is None


def test_rows_and_columns(sheet, sales, again):
    sheet.tables.add_pivot("P", sales, rows=["Region"], columns=["Product"], values={"Units": "sum"})
    assert again().tables["P"].pivot.result == [
        ["Product", "Ink", "Pen", "Grand Total"],
        ["Region", "Units (Sum)", None, None],
        ["East", None, 5, 5],
        ["North", 1, 2, 3],
        ["South", 7, None, 7],
        ["Grand Total", 8, 7, 15],
    ]


def test_dates(sheet, sales, again):
    sheet.tables.add_pivot("P", sales, rows=[("Date", "year"), ("Date", "month_of_year")], values={"Units": "sum"})
    result = again().tables["P"].pivot.result
    assert result[0] == ["Date (Year)", "Date (Month)", "Units (Sum)"]
    assert [row[2] for row in result[1:]] == [4, 2, 6, 4, 5, 9, 15]
    assert result[1][0] == dt.datetime(2025, 1, 1)


def test_several_values(sheet, sales):
    values = {"Units": ["sum", "average"], "Price": "maximum"}
    side = sheet.tables.add_pivot("A", sales, rows=["Region"], values=values)
    assert side.pivot.result[0] == ["Region", "Units (Sum)", "Units (Average)", "Price (Max)"]
    assert side.pivot.result[-1] == ["Grand Total", 15, 3, 50]
    below = sheet.tables.add_pivot("B", sales, rows=["Region"], values=values, values_in="rows")
    assert below.pivot.values_in == "rows"
    assert below.pivot.result[1:4] == [
        ["East", "Units (Sum)", 5],
        [None, "Units (Average)", 5],
        [None, "Price (Max)", 50],
    ]


@pytest.mark.parametrize(
    ("summary", "expected"),
    [
        ("sum", 15),
        ("average", 3),
        ("minimum", 1),
        ("maximum", 5),
        ("count", 5),
        ("count_numbers", 5),
        ("count_unique", 5),
        ("median", 3),
        ("mode", None),
        ("product", 120),
        ("range", 4),
        ("stdev", 2.5**0.5),
        ("stdevp", 2**0.5),
        ("variance", 2.5),
        ("variancep", 2),
    ],
)
def test_summaries(sheet, sales, summary, expected):
    table = sheet.tables.add_pivot("P", sales, values={"Units": summary})
    assert table.pivot.result[1] == [expected if expected is None else pytest.approx(expected)]


@pytest.mark.parametrize(
    ("show_as", "north", "total"),
    [
        ("value", [1, 2, 3], [8, 7, 15]),
        ("percent_of_total", [1 / 15, 2 / 15, 3 / 15], [8 / 15, 7 / 15, 1]),
        ("percent_of_column", [1 / 8, 2 / 7, 3 / 15], [1, 1, 1]),
        ("percent_of_row", [1 / 3, 2 / 3, 1], [8 / 15, 7 / 15, 1]),
        ("percent_of_parent_row", [1 / 8, 2 / 7, 3 / 15], [1, 1, 1]),
        ("percent_of_parent_column", [1 / 3, 2 / 3, 1], [8 / 15, 7 / 15, 1]),
        ("running_total", [1, 7, 8], [8, 7, 15]),
        ("percent_running_total", [1 / 8, 1, 8 / 15], [1, 1, 1]),
        ("index", [15 / 24, 30 / 21, 1], [1, 1, 1]),
    ],
)
def test_show_as(sheet, sales, again, show_as, north, total):
    value = PivotValue("Units", show_as=show_as)
    sheet.tables.add_pivot("P", sales, rows=["Region"], columns=["Product"], values=[value])
    pivot = again().tables["P"].pivot
    assert pivot.values[0].show_as == show_as
    assert pivot.result[3][1:] == pytest.approx(north)
    assert pivot.result[5][1:] == pytest.approx(total)


def test_running_total_in_a_column(sheet, sales, again):
    value = PivotValue("Units", show_as="running_total", running_in="Product")
    sheet.tables.add_pivot("P", sales, rows=["Region"], columns=["Product"], values=[value])
    pivot = again().tables["P"].pivot
    assert pivot.values[0].running_in == "Product"
    # South has no pens: the running total goes on over the gap.
    assert pivot.result[2:5] == [["East", None, 5, 5], ["North", 1, 3, 3], ["South", 7, 7, 7]]


def test_order(sheet, sales, again):
    sheet.tables.add_pivot("A", sales, rows=[PivotField("Region", descending=True)], values={"Units": "sum"})
    sheet.tables.add_pivot("B", sales, rows=[PivotField("Region", sort_by=0)], values={"Units": "sum"})
    sheet.tables.add_pivot("C", sales, rows=[PivotField("Region", sort_by=0, descending=True)], values={"Units": "sum"})
    order = {name: [row[0] for row in again().tables[name].pivot.result[1:-1]] for name in "ABC"}
    assert order == {"A": ["South", "North", "East"], "B": ["North", "East", "South"], "C": ["South", "East", "North"]}
    assert again().tables["C"].pivot.rows == (PivotField("Region", sort_by=0, descending=True),)


def test_hidden_totals(sheet, sales, again):
    layout = {"rows": ["Region", "Product"], "columns": [("Date", "year")], "values": {"Units": "sum"}}
    sheet.tables.add_pivot("P", sales, **layout, total_rows=False, total_columns=False)
    pivot = again().tables["P"].pivot
    assert not pivot.total_rows
    assert not pivot.total_columns
    assert pivot.result[-1][0] == "South"
    assert len(pivot.result[0]) == 4
    pivot.change(rows=[PivotField("Region", totals=False), "Product"], total_rows=True)
    assert [row[0] for row in pivot.result] == [None, "Region", "East", "North", None, "South", "Grand Total"]


def test_refresh_keeps_style(sheet, sales, again):
    table = sheet.tables.add_pivot("P", sales, rows=["Region"], values={"Units": "sum"})
    table["A4"].set_style(bold=True)
    table.columns["B"].size = 150
    sales["D3"] = 100
    sales.rows.insert(1)
    sales["A2:E2"].values = [["West", "Pen", None, 9, 1]]
    assert table.pivot.result[-1] == ["Grand Total", 15]
    table.pivot.refresh()
    assert table.pivot.result[-1] == ["Grand Total", 122]
    read = again().tables["P"]
    assert read.pivot.result == table.pivot.result
    assert read["A4"].value == "South"
    assert read["A4"].style.bold
    assert read.columns["B"].size == 150


def test_change(sheet, sales, again):
    table = sheet.tables.add_pivot("P", sales, rows=["Region"], values={"Units": "sum"})
    table.pivot.change(rows=[], columns=["Product"], values={"Price": "count"})
    assert again().tables["P"].pivot.result == [
        ["Product", "Ink", "Pen", "Grand Total"],
        ["Price (Count All)", 3, 2, 5],
    ]
    with pytest.raises(TypeError, match="no setting row;"):
        table.pivot.change(row=["Region"])


def test_formula_follows_the_pivot(sheet, sales):
    table = sheet.tables.add_pivot("Sums", sales, rows=["Region"], values={"Units": "sum"})
    other = sheet.tables.add("O", [["=Sums::B4"]], header_rows=0)
    sales["A2"] = sales["A3"] = "Alaska"
    table.pivot.refresh()
    assert table["B4"].value == 7
    assert other["A1"].formula == "=Sums::B4"


def test_blank_and_other_kinds(sheet, again):
    rows = [["K", "V"], [None, 1], [True, 2], [3, 4], ["3", 8], ["a", 16], ["A", 32]]
    source = sheet.tables.add("S", rows)
    sheet.tables.add_pivot("P", source, rows=["K"], values={"V": "sum"})
    assert again().tables["P"].pivot.result[1:-1] == [[3, 4], ["3", 8], ["a", 48], ["TRUE", 2], ["(blank)", 1]]


def test_content_is_locked(sheet, sales):
    table = sheet.tables.add_pivot(None, sales, rows=["Region"], values={"Units": "sum"})
    assert table.name == "Sales Pivot"
    for change in (
        lambda: table["B2"].__setattr__("value", 1),
        lambda: table.rows.insert(1),
        lambda: table.columns.delete(0),
    ):
        with pytest.raises(pn.UnsupportedError, match=r"table\.pivot"):
            change()


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({}, "needs rows, columns or values"),
        ({"rows": ["Region", "Region"]}, "only once"),
        ({"rows": ["Region"], "values": {"Units": "total"}}, "summary of a value"),
        ({"rows": [("Date", "decade")]}, "group by one of"),
        ({"rows": [PivotField("Region", sort_by=1)], "values": {"Units": "sum"}}, "sort_by"),
        ({"rows": ["Region"], "values": [PivotValue("Units", show_as="running_total", running_in="Price")]}, "running"),
    ],
)
def test_wrong_settings(sheet, sales, settings, message):
    with pytest.raises(ValueError, match=message):
        sheet.tables.add_pivot("P", sales, **settings)
    assert "P" not in sheet.tables


def test_source_without_values(sheet, sales):
    sales["D2"] = "=1+1"
    with pytest.raises(pn.FormulaError, match="D2"):
        sheet.tables.add_pivot("P", sales, rows=["Region"], values={"Units": "sum"})
    assert "P" not in sheet.tables


def test_nothing_stays_behind(doc, sheet, sales):
    store = doc._context.store
    before, owners = len(store), len(doc._context.engine._owners)
    table = sheet.tables.add_pivot("P", sales, rows=["Region"], columns=["Product"], values={"Units": "sum"})
    size = len(store)
    table.pivot.refresh()
    assert len(store) == size
    table.delete()
    assert (len(store), len(doc._context.engine._owners)) == (before, owners)


def test_repeated_names():
    doc = pn.Document()
    rows = [["R", "P", "U"], ["N", "a", 1], ["N", "b", 2], ["S", "a", 3], ["S", "b", 4]]
    source = doc.sheets[0].tables.add("S", rows)
    for repeat, names in ((False, ["N", None, "S", None]), (True, ["N", "N", "S", "S"])):
        fields = [pn.PivotField("R", repeat_labels=repeat, totals=False), "P"]
        pivot = doc.sheets[0].tables.add_pivot(f"P{repeat}", source, rows=fields, values={"U": "sum"}, total_rows=False)
        assert [row[0] for row in pivot.values[1:]] == names


def test_no_borders(sheet, sales):
    pivot = sheet.tables.add_pivot("P", sales, rows=["Region"], values={"Units": "sum"})
    with pytest.raises(pn.UnsupportedError, match="pivot"):
        pivot["A2"].set_border("red")
