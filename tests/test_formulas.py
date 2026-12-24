import pytest
from conftest import reopen

import pynumbers as pn
from pynumbers.formula.functions import FUNCTION_IDS

FORMULAS = [
    "=1+2*3", "=(1+2)*3", "=-B2", "=2^3", "=B2&\"x\"", "=50%", "=B2=C2", "=B2<>C2", "=B2>=C2", "=B2<=C2",
    "=B2<C2", "=SUM(B2:B4)", "=SUM(B)", "=SUM(2:2)", "=$B$2+B$2+$B2", "=IF(B2>1,\"a\",\"b\")", "=\"say \"\"hi\"\"\"",
    "=TRUE", "={1,2;3,4}", "=SUM(B2:B3,C2)", "=LET(x,B2,x*2)", "=XLOOKUP(\"Ink\",A2:A4,B2:B4)", "=NOW()", "=1.5E20",
]  # fmt: skip


@pytest.mark.parametrize("formula", FORMULAS)
def test_formula_survives(sheet, table, again, formula):
    table["C4"] = formula
    assert again().tables[0]["C4"].formula == formula


@pytest.mark.parametrize("name", sorted(FUNCTION_IDS.keys() - {"LET"}))
def test_every_function_is_written_and_read(name):
    doc = pn.Document()
    table = doc.sheets[0].tables.add("T", size=(2, 2), header_rows=0)
    table["B1"] = f"={name}(A1)"
    assert table["B1"].formula == f"={name}(A1)"


def test_other_table_and_sheet(doc, sheet, table):
    other = doc.sheets.add("Two").tables.add("Refs", size=(3, 1), header_rows=0)
    other["A1"] = "=SUM(Costs::B2:B4)"
    other["A2"] = "=Costs::B2"
    table.name = "Spending"
    assert reopen(doc).sheets["Two"].tables[0]["A1"].formula == "=SUM(Spending::B2:B4)"


def test_typed_signs_are_the_same_operators(table):
    table["C4"] = "=B2≠C2"
    assert table["C4"].formula == "=B2<>C2"


def test_header_names(table, again):
    table["C4"] = "=SUM(Price)"
    assert "B" in again().tables[0]["C4"].formula or "Price" in again().tables[0]["C4"].formula


@pytest.mark.parametrize("bad", ["=SUM(", "=1+", "=NOSUCHFUNCTION(1)", "=)"])
def test_bad_formula(table, bad):
    with pytest.raises(pn.FormulaError):
        table["B2"] = bad


def test_formula_has_no_value_until_the_app_calculates(table):
    table["C4"] = "=1+1"
    assert table["C4"].value is None


def test_at_sign():
    doc = pn.Document()
    table = doc.sheets[0].tables.add("T", [[1, "=@A1:A2"], [2, "=SUM(@A,10)"]], header_rows=0)
    assert [table["B1"].formula, table["B2"].formula] == ["=@A1:A2", "=SUM(@A,10)"]
    doc.calculate()
    assert [table["B1"].value, table["B2"].value] == [1, 12]
