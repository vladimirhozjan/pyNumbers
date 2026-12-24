import pytest

import pynumbers as pn
from pynumbers.charts.kinds import KINDS


@pytest.fixture
def data(sheet):
    rows = [["M", "North", "South"], ["Jan", 3, 50], ["Feb", 6, 4], ["Mar", 30, 90], ["Apr", 5, 7]]
    return sheet.tables.add("Data", rows, header_columns=1)


@pytest.fixture
def chart(sheet, data):
    return sheet.charts.add("column", data["A1:C5"], title="Sales", at=(300, 0))


@pytest.mark.parametrize("kind", KINDS)
def test_kind(sheet, data, again, kind):
    sheet.charts.add(kind, data["B1:C5" if "scatter" in kind or "bubble" in kind else "A1:C5"], title=kind)
    read = again().charts[0]
    assert (read.kind, read.title) == (kind, kind)


def test_data(chart, again):
    read = again().charts[0]
    assert read.categories == ["Jan", "Feb", "Mar", "Apr"]
    assert [(s.name, s.values) for s in read.series] == [("North", [3, 6, 30, 5]), ("South", [50, 4, 90, 7])]


def test_series_in_rows(sheet, data, again):
    sheet.charts.add("line", data["A1:C5"], series_in="rows")
    assert [s.name for s in again().charts[0].series] == ["Jan", "Feb", "Mar", "Apr"]


def test_data_follows_rows(chart, data, again):
    data.rows.insert(2, 1)
    assert [area.name for area in chart.data] == ["B2:B6", "C2:C6"]
    data["A3:C3"] = [["New", 1, 2]]
    assert "New" in again().charts[0].categories


def test_axes(chart, again):
    axis = chart.value_axis
    axis.title, axis.minimum, axis.maximum, axis.steps = "EUR", 0, 100, 4
    axis.format, axis.gridlines, axis.tick_marks = pn.Currency("EUR", 0), "red", "outside"
    chart.category_axis.label_angle = 45
    read = again().charts[0]
    value = read.value_axis
    assert (value.title, value.minimum, value.maximum, value.steps) == ("EUR", 0, 100, 4)
    assert (value.format, value.gridlines.color, value.tick_marks) == (
        pn.Currency("EUR", 0), pn.Color.parse("red"), "outside",
    )  # fmt: skip
    assert read.category_axis.label_angle == 45


def test_series_look(sheet, data, again):
    series = sheet.charts.add("line", data["A1:C5"]).series[0]
    series.stroke, series.symbol, series.symbol_size, series.curved = pn.Stroke("teal", 3), "diamond", 9, True
    series.value_labels = True
    series.label_format = pn.Number(1)
    series.set_trend_line("linear")
    series.set_error_bars("fixed", 2)
    read = again().charts[0].series[0]
    assert (read.stroke, read.symbol, read.symbol_size, read.curved) == (pn.Stroke("teal", 3), "diamond", 9, True)
    assert read.value_labels and read.label_format == pn.Number(1)
    assert read.trend_line == "linear"
    assert read.error_bars[:2] == ("fixed", 2)


def test_chart_look(chart, again):
    chart.background, chart.border, chart.corner_radius = "ivory", "blue", 0.5
    chart.column_gap, chart.category_gap, chart.legend = 10, 60, False
    chart.add_reference_line("average")
    chart.add_reference_line(20, label="Goal")
    read = again().charts[0]
    assert (read.background, read.corner_radius) == (pn.Color.parse("ivory"), 0.5)
    assert (read.column_gap, read.category_gap, read.legend) == (10, 60, False)
    assert [line.value for line in read.reference_lines] == ["average", 20]


def test_change_kind(chart, again):
    chart.kind = "bar"
    assert again().charts[0].kind == "bar"


def test_points_that_the_app_leaves_out(doc, sheet):
    """Hidden cells and footers are no points; cells apart from each other are."""
    table = sheet.tables.add("T", [["K", "V"], *[[f"k{i}", i] for i in range(6)], ["sum", 15]], footer_rows=1)
    chart = sheet.charts.add("column", table["A1:B7"])
    table.rows[2].hidden = True
    doc.to_bytes()
    assert chart.series[0].values == [0, 2, 3, 4, 5]
    assert chart.categories == ["k0", "k2", "k3", "k4", "k5"]
    chart.shows_hidden_cells = True
    table["B2"] = 9
    doc.to_bytes()
    assert chart.series[0].values == [9, 1, 2, 3, 4, 5]
    assert chart.categories == ["k0", "k1", "k2", "k3", "k4", "k5"]
    table.rows[2].hidden = False
    assert not any(row.hidden for row in table.rows)
