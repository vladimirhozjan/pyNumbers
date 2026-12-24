import datetime as dt
from decimal import Decimal

import pytest

import pynumbers as pn
from pynumbers.values import from_seconds, to_seconds


@pytest.mark.parametrize(
    "value",
    [
        "text", "", "čšž 日本 🎉", "two\nlines", 0, 7, -3, 12.5, 1e300, -1e-300, 0.1, 123456789012345, True, False,
        dt.datetime(2026, 3, 4, 15, 30), dt.datetime(1850, 1, 1), dt.datetime(1, 1, 1),
        dt.timedelta(hours=1, minutes=30), None,
    ],
)  # fmt: skip
def test_value_survives(table, again, value):
    table["B2"] = value
    assert again().tables["Costs"]["B2"].value == value


def test_a_date_becomes_midnight(table, again):
    table["B2"] = dt.date(2026, 3, 4)
    assert again().tables[0]["B2"].value == dt.datetime(2026, 3, 4)


def test_decimal(table, again):
    table["B2"] = Decimal("0.10")
    assert again().tables[0]["B2"].value == 0.1


def test_wrong_type(table):
    with pytest.raises(TypeError, match="cannot hold"):
        table["A1"] = object()


def test_wrong_address(table):
    with pytest.raises(IndexError, match="outside the table"):
        table["Z99"].value  # noqa: B018


def test_block(table, again):
    table["A2:B3"] = [["x", 1], ["y", 2]]
    assert again().tables[0]["A2:B3"].values == [["x", 1], ["y", 2]]
    table["A2:B3"].clear()
    assert again().tables[0]["A2:B3"].values == [[None, None], [None, None]]


def test_column_and_row(table):
    assert [row[0] for row in table["B"].values] == ["Price", 12.5, 30, 1.5]
    assert table.rows[1].values == ["Paper", 12.5, 4]
    assert table[2, 1].value == 30


def test_rich_text(table, again):
    text = pn.RichText("Plain ").add("bold", bold=True).add(" link", link="https://example.com")
    table["A2"] = text
    read = again().tables[0]["A2"].rich_text
    assert str(read) == "Plain bold link"
    assert read.links == ["https://example.com"]
    assert [run.text for run in read.runs if run.style.bold] == ["bold"]


def test_merge(table, again):
    table["A2:B3"].merge()
    read = again().tables[0]
    assert [area.name for area in read.merges] == ["A2:B3"]
    read["A2:B3"].unmerge()
    assert read.merges == []


def test_comment_and_reply(table, again):
    comment = pn.Comment("Check", author="Ana")
    comment.reply("Done", author="Bor")
    table["B2"].comment = comment
    read = again().tables[0]["B2"].comment
    assert (read.text, read.author) == ("Check", "Ana")
    assert [(r.text, r.author) for r in read.replies] == [("Done", "Bor")]
    table["B2"].comment = None
    assert again().tables[0]["B2"].comment is None


FORMATS = [
    (3.14159, pn.Number(2, thousands=True)),
    (99.5, pn.Currency("EUR", 2)),
    (0.256, pn.Percentage(1)),
    (0.375, pn.Fraction()),
    (123456, pn.Scientific(3)),
    (255, pn.Base(16)),
    (dt.datetime(2026, 12, 24), pn.Date("d. MMMM yyyy")),
    (dt.timedelta(minutes=90), pn.Duration()),
    ("007", pn.Text()),
    (True, pn.Checkbox()),
    (3, pn.Rating()),
    (30, pn.Slider(0, 100, 5)),
    (4, pn.Stepper(0, 10, 1)),
    ("mid", pn.PopUp(["low", "mid", "high"])),
]


@pytest.mark.parametrize(("value", "look"), FORMATS, ids=lambda x: type(x).__name__)
def test_format(table, again, value, look):
    table["B2"] = value
    table["B2"].format = look
    cell = again().tables[0]["B2"]
    assert cell.value == value
    assert cell.format == look


def test_style(table, again):
    table["A2:A3"].set_style(
        bold=True, italic=True, underline=True, size=14, font="Helvetica", color="red", fill="yellow",
        align="center", valign="middle",
    )  # fmt: skip
    style = again().tables[0]["A3"].style
    assert style.bold and style.italic and style.underline
    assert (style.size, style.align, style.valign) == (14, "center", "middle")
    assert style.color == pn.Color.parse("red")
    assert style.fill == pn.Color.parse("yellow")


def test_unknown_style_part(table):
    with pytest.raises((TypeError, ValueError)):
        table["A1"].set_style(colour="red")


def test_borders(table, again):
    table["A2:B3"].set_border(pn.Stroke("red", 2), inside=pn.Stroke("blue", 1, "dashed"))
    borders = again().tables[0]["A2"].borders
    assert borders["top"] == pn.Stroke("red", 2)
    assert borders["right"].width == 1


def test_gradient_fill(table, again):
    table["A2"].set_style(fill=pn.Gradient("white", "blue"))
    assert isinstance(again().tables[0]["A2"].style.fill, pn.Gradient)


@pytest.mark.parametrize("day", [(1, 1, 1), (1, 1, 3), (99, 12, 31), (1500, 2, 28), (1582, 10, 4), (1582, 10, 15)])
def test_old_dates(day):
    """Before 1582 the app counts in the Julian calendar, where October 4 was the day before October 15."""
    assert from_seconds(to_seconds(dt.datetime(*day))) == dt.datetime(*day)
    assert to_seconds(dt.datetime(1582, 10, 15)) - to_seconds(dt.datetime(1582, 10, 4)) == 86400
