"""What happens when the caller makes a mistake: nothing gets lost in silence, and the message says what works."""

import datetime as dt

import pytest

import pynumbers as pn
from pynumbers import when


@pytest.fixture
def table():
    rows = [["Name", "Day", "Sum"], ["Ana", dt.date(2026, 1, 5), 3], ["Bor", dt.date(2026, 2, 6), 4]]
    return pn.Document().sheets[0].tables.add("T", rows)


def line_chart(table):
    return table.sheet.charts.add("line", table["A1:C3"])


MISTAKES = [
    (lambda t: t.append("abc"), TypeError, "list of values"),
    (lambda t: t.append({"Prce": 5}), KeyError, "no column titled 'Prce'"),
    (lambda t: t.write([{"Name": "Cene"}]), TypeError, "list of values"),
    (lambda t: t["Prce"], IndexError, "neither an address nor a column title"),
    (lambda t: t["Summ"], IndexError, "did you mean 'Sum'?"),
    (lambda t: t[1.0, 1], TypeError, "whole numbers"),
    (lambda t: t.sheet.tables.add([["a", 1]]), TypeError, "name comes first"),
    (lambda t: t.sheet.tables.add_pivot("P", t, values=["Sum"]), TypeError, "'sum'"),
    (lambda t: t["C2"].set_style(bold="yes"), TypeError, "True or False"),
    (lambda t: t["C2"].set_style(size="12"), TypeError, "a number"),
    (lambda t: pn.Date("%d.%m.%Y"), ValueError, "dd. MM. yyyy"),
    (lambda t: t["C2"].set_format(pn.Percentage("1")), TypeError, "whole number"),
    (lambda t: pn.RichText().paragraph("x", list="number"), ValueError, "'numbered'"),
    (lambda t: setattr(t["C2"], "formula", "=Sheet1!B2"), pn.FormulaError, "::"),
    (lambda t: t["Z9"], IndexError, "3 rows and 3 columns"),
    (lambda t: t.sort(["Name", "Sum"]), TypeError, "name a column"),
    (lambda t: t.filter("Sum", 5), TypeError, "when.equal(5)"),
    (lambda t: t["C2"].highlight(when.greater_than(1)), TypeError, "Rule(when"),
    (lambda t: t["C2"].set_style(colour="red"), TypeError, "use 'color'"),
    (lambda t: t["C2"].set_style(boldd=True), TypeError, "did you mean 'bold'?"),
    (lambda t: t["C2"].set_style(color="redd"), ValueError, "not a colour"),
    (lambda t: t["C2"].set_style(color=(300, 0, 0)), ValueError, "from 0 to 255"),
    (lambda t: t["C2"].set_style(color=(0.5, 0, 0)), ValueError, "Color(1, 0.5, 0)"),
    (lambda t: t["C2"].set_format("currency"), TypeError, "Currency('EUR')"),
    (lambda t: t["C2"].set_format(pn.Duration("h:mm")), ValueError, "'hours'"),
    (lambda t: pn.PopUp("abc"), TypeError, "as a list"),
    (lambda t: pn.RichText().add(field="page"), ValueError, "'page_number'"),
    (lambda t: t.sheet.charts.add("column", "A1:C3"), TypeError, "table['A1:C5']"),
    (lambda t: setattr(line_chart(t), "legend", "bottom"), TypeError, "legend_frame"),
    (lambda t: setattr(line_chart(t).series[0], "fill", "red"), ValueError, "use series.stroke"),
    (lambda t: setattr(line_chart(t).series[0], "symbol", "blob"), ValueError, "'circle'"),
    (lambda t: setattr(t.sheet.document, "locale", "Slovenian"), ValueError, "'sl_SI'"),
    (lambda t: setattr(t.sheet.document, "locale", "xx_YY"), ValueError, "not a language"),
    (lambda t: t.sheet.document.save("costs.xlsx"), ValueError, "export()"),
    (lambda t: setattr(t["C2"], "formula", "=SUM(B2"), pn.FormulaError, "closing bracket"),
    (lambda t: setattr(t["C2"], "formula", "=SUM(B2;B3)"), pn.FormulaError, "comma"),
]


@pytest.mark.parametrize(("mistake", "error", "message"), MISTAKES, ids=lambda x: x if isinstance(x, str) else "")
def test_message(table, mistake, error, message):
    with pytest.raises(error) as caught:
        mistake(table)
    assert message in str(caught.value)


def test_rows_of_dicts(table):
    made = table.sheet.tables.add("D", [{"Name": "Ana", "Sum": 1}, {"Sum": 2, "Town": "Ptuj"}])
    made.append({"Town": "Celje"})
    assert made.values == [["Name", "Sum", "Town"], ["Ana", 1, None], [None, 2, "Ptuj"], [None, None, "Celje"]]


def test_column_by_title(table):
    assert table["Sum"].name == "C1:C3"
    assert table["B"].name == "B1:B3"


def test_cells_of_a_row(table):
    row = next(row for row in table.rows if row["Name"].value == "Bor")
    assert (row["Sum"].name, row[1].name, row.cells[-1].name, table.columns["Sum"][1].name) == ("C3", "B3", "C3", "C2")


def test_objects_after_a_line(table):
    line = table.sheet.lines.add((0, 500), (50, 550))
    assert table.sheet.tables.add("X", [[1]]).position[1] > line.position[1]


def test_changes_of_a_comment_are_kept(table):
    table["A2"].comment = "Look"
    comment = table["A2"].comment
    comment.reply("Done", author="Bor").reply("Thanks")
    comment.text = "Look here"
    comment.replies[0].text = "Done today"
    read = pn.Document(table.sheet.document.to_bytes()).sheets[0].tables[0]["A2"].comment
    assert (read.text, [reply.text for reply in read.replies]) == ("Look here", ["Done today", "Thanks"])


def test_pivot_fields_as_a_dict(table):
    pivot = table.sheet.tables.add_pivot("P", table, columns={"Day": "quarter"}, values={"Sum": "sum"}).pivot
    assert pivot.columns[0].by == "quarter"


def test_fold_a_group_by_date_or_title(table):
    table.categories.group_by(("Day", "month"))
    table.categories.collapse(dt.date(2026, 1, 1))
    table.categories.collapse("february 2026")
    assert all(group.collapsed for group in table.categories.groups)


def test_fill_of_symbols(table):
    series = line_chart(table).series[0]
    series.symbol_fill = "gold"
    assert series.symbol_fill == pn.Color.parse("gold")


def test_next_object_goes_below_groups_and_totals(table):
    sheet, height = table.sheet, table.size[1]
    table.categories.group_by("Name")
    pivot = sheet.tables.add_pivot("P", table, rows=["Name"], values={"Sum": "sum"})
    assert pivot.position[1] > height + 3 * 20  # A row of titles and two groups.
    below = sheet.tables.add("Below", [["x"]])
    assert below.position[1] > pivot.position[1] + len(pivot.pivot.result) * 20


def test_public_names():
    assert "Document" in dir(pn) and "seed" not in dir(pn)
