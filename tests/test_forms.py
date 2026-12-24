"""Forms and their tables."""

import pytest
from conftest import reopen

import pynumbers as pn


@pytest.fixture
def people(sheet):
    return sheet.tables.add("People", [["Name", "Age"], ["Ana", 31], ["Bor", 28]])


def test_make_and_fill(doc, people):
    doc.sheets.add("Last")
    form = doc.sheets.add_form(people)
    assert [s.name for s in doc.sheets] == ["Sheet 1", "People Form", "Last"]
    form.add({"Age": 5, "Name": "Cene"})
    form.add({"Name": "Dan"})
    read = reopen(doc).sheets["People Form"]
    assert isinstance(read, pn.Form)
    assert read.table.name == "People"
    assert read.fields == ["Name", "Age"]
    assert read.records[2:] == [{"Name": "Cene", "Age": 5}, {"Name": "Dan", "Age": None}]
    with pytest.raises(KeyError, match="no field 'Town'"):
        form.add({"Town": "Ptuj"})


def test_life_of_a_form(doc, sheet, people):
    form = doc.sheets.add_form(people)
    assert doc.sheets.add_form(people).name == "People Form-1"
    form.name = "Entry"
    copy = form.duplicate()
    assert (copy.name, copy.table) == ("Entry-1", people)
    copy.delete()
    other = sheet.tables.add("Other", [["A"], [1]])
    form.table = other
    assert form.records == [{"A": 1}]
    other.delete()
    assert reopen(doc).sheets["Entry"].table is None
    with pytest.raises(LookupError, match="no table"):
        _ = form.records


def test_tables_without_a_form(doc, sheet, people):
    sheet.tables.add("Plain", [[1]], header_rows=0)
    people["A2:B2"].merge()
    for name in ("Plain", "People"):
        with pytest.raises(ValueError, match=r"header row|merged"):
            doc.sheets.add_form(sheet.tables[name])
    assert len(doc.sheets) == 1
