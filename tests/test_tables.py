import datetime as dt
from io import BytesIO

import pytest
from conftest import reopen

import pynumbers as pn
from pynumbers import when
from pynumbers.tables.predicates import FILTER_ONLY


def test_values(table, again):
    assert again().tables["Costs"].values == [
        ["Item", "Price", "Count"], ["Paper", 12.5, 4], ["Ink", 30, 2], ["Pen", 1.5, 10],
    ]  # fmt: skip


def test_grow_and_shrink(table, again):
    table.append(["Glue", 5, 1])
    table.resize(6, 4)
    read = again().tables[0]
    assert (read.row_count, read.column_count) == (6, 4)
    assert read["A5"].value == "Glue"
    table.resize(2, 2)
    assert again().tables[0].values == [["Item", "Price"], ["Paper", 12.5]]


def test_lines(table, again):
    table["C3"] = "=B2+B3"
    table.rows.insert(2, 1)
    table.columns.insert("B", 1)
    read = again().tables[0]
    assert read["D4"].formula == "=C2+C4"
    table.rows.delete(2)
    table.columns.delete("B")
    assert again().tables[0]["C3"].formula == "=B2+B3"
    table.rows.move(1, 3)
    assert [r[0] for r in again().tables[0].values] == ["Item", "Ink", "Pen", "Paper"]


def test_line_settings(table, again):
    table.rows[1].size = 44
    table.columns["B"].size = 150
    table.rows[2].hidden = True
    read = again().tables[0]
    assert (read.rows[1].size, read.columns["B"].size, read.rows[2].hidden) == (44, 150, True)


def test_headers(sheet, again):
    table = sheet.tables.add("H", size=(6, 4), header_rows=2, header_columns=1, footer_rows=1)
    table.freeze_header_rows = table.repeat_header_rows = True
    read = again().tables["H"]
    assert (read.header_rows, read.header_columns, read.footer_rows) == (2, 1, 1)
    assert read.freeze_header_rows and read.repeat_header_rows
    assert read.body.name == "B3:D5"


def test_name(table, again):
    table.name = "Other"
    table.name_visible = False
    table.caption = "Note"
    read = again().tables["Other"]
    assert not read.name_visible
    assert read.caption == "Note"


def test_look(table, again):
    table.alternating_rows = True
    table.alternating_fill = "lightblue"
    table.style_preset = 3
    table.outline = False
    read = again().tables[0]
    assert read.alternating_rows and read.style_preset == 3 and not read.outline


def test_sort(table, again):
    table.sort("Price", descending=True)
    assert [r[0] for r in again().tables[0].values] == ["Item", "Ink", "Paper", "Pen"]


CONDITIONS = [
    when.equal(5), when.not_equal(5), when.greater_than(5), when.at_least(5), when.less_than(5), when.at_most(5),
    when.between(1, 9), when.not_between(1, 9), when.equal("a"), when.not_equal("a"), when.text_begins_with("a"),
    when.text_ends_with("a"), when.text_contains("a"), when.text_lacks("a"), when.today(), when.yesterday(),
    when.tomorrow(), when.before(dt.date(2026, 1, 1)), when.after(dt.date(2026, 1, 1)), when.in_this("month"),
    when.in_next(3, "weeks"), when.in_last(3, "days"), when.blank(), when.not_blank(), when.top(3), when.bottom(3),
    when.above_average(), when.below_average(),
    when.duplicate(), when.unique(), when.top(20, percent=True), when.bottom(20, percent=True), when.in_this("quarter"),
    when.exactly(3, "weeks"),
    when.exactly(2, "months", ago=True), when.exactly(1, "years"), when.sooner_than(3, "days"),
    when.later_than(2, "quarters", ago=True), when.in_range(1, 3, "weeks", ago=True), when.in_range(1, 3, "months"),
    when.checked(), when.not_checked(), when.positive(), when.negative(),
    when.text_not_begins_with("a"), when.text_not_ends_with("a"),
]  # fmt: skip


@pytest.mark.parametrize("condition", CONDITIONS, ids=str)
def test_filter(table, again, condition):
    table.filter("B", condition)
    read = again().tables[0].filters
    assert list(read) == [("B", condition)]
    assert read.enabled


def test_filter_leaves_hiding_to_the_app(table, again):
    table.filter("Price", when.greater_than(10))
    table.filters.match_all = False
    table.filters.enabled = False
    read = again().tables[0].filters
    assert not read.enabled and not read.match_all and len(read) == 1
    table.filters.clear()
    assert len(again().tables[0].filters) == 0


# The app offers conditions that need the whole column for filters only.
@pytest.mark.parametrize("condition", [c for c in CONDITIONS if c.name not in FILTER_ONLY], ids=str)
def test_highlight(table, again, condition):
    rule = pn.Rule(condition, fill="salmon", bold=True)
    table["B2:B4"].highlight(rule)
    assert again().tables[0]["B3"].rules == [rule]


def test_categories(sheet, again):
    day = dt.datetime
    rows = [
        ["Region", "When", "Price"],
        ["N", day(2026, 1, 5), 1],
        ["S", day(2026, 1, 9), 2],
        ["N", day(2026, 2, 7), 4],
    ]
    table = sheet.tables.add("T", rows)
    table.categories.group_by("Region", ("When", "month"), summaries={"Price": "sum"})
    read = again().tables["T"].categories
    assert [(g.value, g.rows) for g in read.groups] == [("N", [1, 3]), ("S", [2])]
    assert [g.value for g in read.groups[0].groups] == [day(2026, 1, 1), day(2026, 2, 1)]
    assert read.summaries == {"C": "sum"}
    table.append(["W", day(2026, 1, 1), 8])
    assert [g.value for g in again().tables["T"].categories.groups] == ["N", "S", "W"]
    assert all(group.summaries.keys() == {"C"} for group in read.groups)
    table.categories.remove()
    assert not again().tables["T"].categories


def test_collapsed_groups(sheet, again):
    table = sheet.tables.add("T", [["K", "L", "V"], ["a", "x", 1], ["b", "x", 2], ["b", "y", 3]])
    table.categories.group_by("K", "L")
    table.categories.collapse("a")
    table.categories.collapse("b", "y")
    first, second = again().tables[0].categories.groups
    assert first.collapsed and not second.collapsed
    assert [g.collapsed for g in second.groups] == [False, True]
    table.categories.expand("a")
    assert not again().tables[0].categories.groups[0].collapsed
    table.categories.expand()
    assert not again().tables[0].categories.groups[1].groups[1].collapsed
    with pytest.raises(KeyError, match="no group 'z'"):
        table.categories.collapse("z")


def test_delete(doc, sheet, table):
    table.delete()
    assert len(reopen(doc).sheets[0].tables) == 0


def test_large_table(sheet, again):
    rows = [[r, r * 0.5, f"row {r}"] for r in range(3000)]
    sheet.tables.add("Big", rows, header_rows=0)
    assert again().tables["Big"].values == rows


def test_wrong_unit():
    with pytest.raises(ValueError, match="days, weeks, months, years"):
        when.in_last(3, "day")


def test_misspelled_setting(table):
    with pytest.raises(AttributeError):
        table.header_row = 2


def test_show_only(sheet, again):
    table = sheet.tables.add("T", [["Key", "Value"], ["a", 1], [None, True]])
    table.filters.show_only("Key", "a", None)
    table.filters.show_only("Value", 1, False)
    expected = [("A", when.equal("a")), ("A", when.blank()), ("B", when.equal(1)), ("B", when.is_false())]
    assert list(again().tables["T"].filters) == expected


def test_no_borders_with_categories():
    """Grouping removes own borders, and there are none until the categories go."""
    doc = pn.Document()
    table = doc.sheets[0].tables.add("T", [["k", "v"], ["a", 1], ["b", 2]])
    table["A2"].set_border("red")
    table.categories.group_by("A")
    assert table["A2"].borders["top"] is None
    with pytest.raises(pn.UnsupportedError, match="categories"):
        table["A2"].set_border("red")
    table.rows.insert(1)
    read = pn.Document(BytesIO(doc.to_bytes())).sheets[0].tables[0]
    assert not read._data.model.HasField("borders") and read["A3"].borders["top"] is None
    table.categories.remove()
    table["A2"].set_border("red")
    assert table["A2"].borders["top"].color == pn.Color.parse("red")


def test_borders_of_neighbours_join(table):
    """The same line on cell after cell is stored once, and the newest line still wins."""
    red, blue = pn.Stroke("red", 1), pn.Stroke("blue", 2)
    for row in range(3):
        for column in range(3):
            table[row, column].set_border(bottom=red, right=red)
    borders = table._data.borders
    layers = [borders._store[identifier] for identifier in borders._layers.values()]
    assert {len(layer.borders) for layer in layers} == {1}
    table["B2"].set_border(bottom=blue)
    table["A2"].set_border(bottom=red)
    assert [table[1, column].borders["bottom"] for column in range(3)] == [red, blue, red]
    assert table["B3"].borders["top"] == blue
