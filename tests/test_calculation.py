"""Own calculation against the results of the app.

The documents in ``data/calculated`` were calculated by Numbers 16. They hold about 7,500 formulas:
every function, every kind of argument, whole columns, spills, errors and automatic formats.
"""

import datetime as dt
import json
import math
from pathlib import Path

import pytest

import pynumbers as pn
from pynumbers import formats
from pynumbers.calculation import values
from pynumbers.calculation.functions import FUNCTIONS
from pynumbers.display import show
from pynumbers.formula.functions import FUNCTION_IDS

DATA = Path(__file__).parent / "data"
DOCUMENTS = sorted((DATA / "calculated").glob("*.numbers"))
DAY = dt.datetime(2026, 12, 24, 3, 50)  # When the app calculated the documents.

NOT_THE_SAME = {
    "Data::$caverage $datenum (Average)",  # The mean of a day and the number 1: the app is half a second off.
    "AREAS(UNION.RANGES(FALSE,Data::A1:A2,Data::B3))",
    "REFERENCE.NAME(Data::$A$1)",
    "XMATCH(4,Data::E1:E8,0,-2)",  # Halving a list that is not sorted: the result means nothing.
}
WRONG_KIND = ("RATE(", "DATE(", "NUMTOBASE(")
"""In "arguments", some of these get TRUE or a blank cell for a number: rates that solve nothing, the year 0."""
VARIES = ("NOW(", "TODAY(", "RAND", "STOCK", "CURRENCY(")


def cells(doc):
    for sheet in doc.sheets:
        for table in sheet.tables:
            for row, column, _ in table._data.formulas():
                yield table[row, column]


def close(theirs, ours):
    if isinstance(theirs, pn.CellError) or isinstance(ours, pn.CellError):
        return type(theirs) is type(ours)
    if isinstance(theirs, bool) or isinstance(ours, bool):
        return theirs is ours
    if isinstance(theirs, dt.timedelta) and isinstance(ours, dt.timedelta):
        return abs(theirs - ours) < dt.timedelta(milliseconds=1)
    if isinstance(theirs, (int, float)) and isinstance(ours, (int, float)):
        return math.isclose(theirs, ours, rel_tol=1e-9, abs_tol=1e-13)
    return type(theirs) is type(ours) and theirs == ours


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda p: p.stem)
def test_same_results_as_the_app(path, monkeypatch):
    monkeypatch.setattr(values, "now", lambda: DAY)
    doc = pn.Document(path)
    theirs = {(cell.table.name, cell.name): cell.value for cell in cells(doc)}
    doc.calculate()
    wrong = []
    for cell in cells(doc):
        formula = (cell.formula or "=").removeprefix("=")
        if formula in NOT_THE_SAME or any(name in formula for name in VARIES):
            continue
        expected = theirs[cell.table.name, cell.name]
        if path.stem == "arguments" and formula.lstrip("(").startswith(WRONG_KIND):
            continue
        if formula.endswith('&""') and isinstance(expected, str):
            continue  # Texts of formats: see test_automatic_formats and test_shown.
        if not close(expected, cell.value):
            wrong.append((cell.table.name, cell.name, formula, expected, cell.value))
    assert not wrong
    assert len(theirs) >= 5


def test_automatic_formats():
    """The format that a result gets from the cells it was made of."""
    doc = pn.Document(DATA / "calculated/formats.numbers")
    results = doc.sheets[0].tables["E"]
    theirs = [cell.text for cell in results["A1:A175"] if "NOW" not in cell.formula]
    doc.calculate()
    ours = [cell.text for cell in results["A1:A175"] if "NOW" not in cell.formula]
    same = sum(a == b or a[:12] == b[:12] for a, b in zip(theirs, ours, strict=True))
    assert same >= len(theirs) - 1


def test_every_function_is_known():
    assert set(FUNCTION_IDS) <= set(FUNCTIONS)


def _read(value):
    if isinstance(value, dict):
        if "error" in value:
            return None
        return dt.datetime.fromisoformat(value["date"]) if "date" in value else dt.timedelta(seconds=value["seconds"])
    return value


LANGUAGES = json.loads((DATA / "languages.json").read_text("utf-8"))


@pytest.mark.parametrize("name", LANGUAGES)
def test_languages(name, monkeypatch):
    """The app reads and writes texts in the language of the document."""
    monkeypatch.setattr(values, "now", lambda: DAY)
    doc = pn.Document()
    doc.locale = name
    table = doc.sheets[0].tables.add("T", [[formula] for formula in LANGUAGES[name]], header_rows=0)
    doc.calculate()
    results = {cell.formula: (_read(LANGUAGES[name][cell.formula]), cell.value) for cell in table["A"]}
    wrong = {
        formula: pair
        for formula, pair in results.items()
        if not (isinstance(pair[1], pn.CellError) if pair[0] is None else close(*pair))
    }
    assert not wrong
    assert len(results) >= 30


def test_shown():
    """Values and formats with the text that the app shows for them."""
    known = vars(formats) | {"pn": pn}
    for expression, value, text in json.loads((DATA / "shown.json").read_text("utf-8")):
        assert show(_read(value), eval(expression, known)) == text, (expression, value)


def filled(doc):
    table = doc.sheets[0].tables.add("T", [[None] * 5 for _ in range(12)], header_rows=0)
    table["A1"].value = "=SEQUENCE(3)"
    table["C1"].value = "=SUM(A1#)"
    table["E1"].value = "=1/0"
    assert doc.calculate() == []
    return table


def test_spill(tmp_path):
    doc = pn.Document()
    table = filled(doc)
    assert [cell.value for cell in table["A1:A4"]] == [1, 2, 3, None]
    assert table["A2"].spilled_from.name == "A1"
    assert table["A1"].spilled_from is None and table["A2"].formula is None
    assert table["C1"].value == 6
    doc.save(tmp_path / "a.numbers")
    again = pn.Document(tmp_path / "a.numbers").sheets[0].tables["T"]
    assert [cell.value for cell in again["A1:A4"]] == [1, 2, 3, None]
    assert again["A3"].spilled_from.name == "A1"


@pytest.mark.parametrize("change", ["value", "formula", "clear"])
def test_spill_goes_with_its_formula(change):
    doc = pn.Document()
    table = filled(doc)
    if change == "value":
        table["A1"].value = 7
    elif change == "formula":
        table["A1"].value = "=SEQUENCE(2)"
    else:
        table["A1"].clear()
    assert table["A2"].value is None and table["A3"].value is None
    doc.calculate()
    assert table["A2"].value == (2 if change == "formula" else None)


def test_spill_blocked():
    doc = pn.Document()
    table = doc.sheets[0].tables.add("T", [["=SEQUENCE(2)"], ["x"], ["=SEQUENCE(9)"]], header_rows=0)
    doc.calculate()
    assert "in the way" in table["A1"].value.message
    assert "fit" in table["A3"].value.message


def test_error_messages():
    doc = pn.Document()
    table = filled(doc)
    assert table["E1"].value.message == "division by zero"
    read = pn.Document(DATA / "calculated/ranges.numbers").sheets[0].tables["U"]
    assert read["A11"].value.message == "the formula refers to itself"


def market():
    doc = pn.Document()
    formulas = [
        '=STOCK("aapl")', '=STOCK("AAPL","name")', '=STOCK("AAPL",3)', '=STOCK("AAPL",8)', '=STOCK("AAPL",13)',
        '=STOCK("AAPL",26)', '=CURRENCY("USD","EUR")', '=CURRENCY("EUR","USD")', '=CURRENCY("EUR","EUR")',
        '=CURRENCY("USD","EUR","name")', '=CURRENCYCONVERT(100,"EUR")', '=CURRENCYCONVERT("€5","USD")',
        '=STOCKH("AAPL",0,DATE(2024,6,3))', '=CURRENCYH("USD","EUR","high",DATE(2024,6,3))', '=CURRENCY("USD","XX")',
        '=CURRENCYCONVERT("€5")', "=CURRENCYCONVERT(5)",
    ]  # fmt: skip
    return doc, doc.sheets[0].tables.add("T", [[formula] for formula in formulas], header_rows=0)


def test_prices_and_rates():
    doc, table = market()
    apple = {"price": 342.43, "name": "Apple Inc.", "percent change": 0.0026, "volume": 50080500, "currency": "USD"}
    left = doc.calculate(stocks={"AAPL": apple}, rates={("USD", "EUR"): 0.8})
    assert [cell.name for cell in left] == ["A13", "A14"]  # Only a function can tell the past.
    assert [cell.text for cell in table["A1:A12"]] == [
        "$342.43", "Apple Inc.", "0.26%", "50,080,500", "", "", "€0.80", "$1.25", "€1.00", "USD/EUR", "€80.00", "$6.25",
    ]  # fmt: skip
    assert isinstance(table["A5"].value, pn.CellError)
    assert isinstance(table["A15"].value, pn.CellError)
    assert [cell.text for cell in table["A16:A17"]] == ["$6.25", "$5.00"]


def test_past_prices_and_rates():
    doc, table = market()
    asked = []

    def stocks(symbol, day):
        asked.append((symbol, day))
        return 194.03

    def rates(one, other, day):
        return {"high": 0.93, "price": 0.92}

    assert not doc.calculate(stocks=stocks, rates=rates)
    assert (table["A13"].value, table["A14"].value) == (194.03, 0.93)
    assert ("AAPL", dt.date(2024, 6, 3)) in asked
    assert ("AAPL", None) in asked


def test_what_only_the_app_can():
    doc = pn.Document()
    table = doc.sheets[0].tables.add("T", [['=STOCK("AAPL")', "=1+1"]], header_rows=0)
    left = doc.calculate()
    assert [cell.name for cell in left] == ["A1"]
    assert table["B1"].value == 2


def test_text():
    doc = pn.Document()
    table = doc.sheets[0].tables.add("T", [[1234.5, 0.125, None, "x", dt.date(2025, 3, 14)]], header_rows=0)
    table["A1"].format = pn.Currency("EUR")
    table["B1"].format = pn.Percentage(1)
    table["E1"].format = pn.Date("d. M. yyyy")
    assert [cell.text for cell in table["A1:E1"]] == ["€1,234.50", "12.5%", "", "x", "14. 3. 2025"]


def test_date_that_python_does_not_have():
    """DATE(0,2,31): the app has a year 0, Python begins with year 1."""
    read = pn.Document(DATA / "calculated/arguments.numbers")
    assert "Python has no dates" in " ".join(str(cell.value) for cell in cells(read))


def test_place_functions_do_not_read_their_argument():
    """=COLUMN(B) in column B is no circle."""
    doc = pn.Document()
    table = doc.sheets[0].tables.add("T", [["=ROW(A1)", "=COLUMN(B)", "=ROWS(C1:C2)"], [None] * 3], header_rows=0)
    doc.calculate()
    assert [cell.value for cell in table["A1:C1"]] == [1, 2, 2]
