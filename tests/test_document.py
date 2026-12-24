import pytest
from conftest import reopen

import pynumbers as pn


def test_sheets(doc):
    doc.sheets[0].name = "One"
    doc.sheets.add("Two")
    doc.sheets.add("Three", at=0)
    doc.sheets["Two"].hidden = True
    doc.sheets["Two"].background = "lightblue"
    doc.sheets["Two"].tab_color = "red"
    read = reopen(doc)
    assert [s.name for s in read.sheets] == ["Three", "One", "Two"]
    assert read.sheets["Two"].hidden and read.sheets["Two"].background == pn.Color.parse("lightblue")
    doc.sheets.move(doc.sheets["Three"], 2)
    doc.sheets.remove(doc.sheets["One"])
    assert [s.name for s in reopen(doc).sheets] == ["Two", "Three"]


def test_page(doc, sheet, again):
    page = sheet.page
    page.portrait, page.fit_to_width, page.scale, page.margins = False, False, 0.6, 30
    page.first_page_number, page.order, page.right_to_left = 5, "across", True
    page.header.left = "Report"
    page.footer.center = pn.RichText("Page ").add(field="page_number")
    doc.paper, doc.locale = "a3", "sl_SI"
    read = again().page
    assert (read.portrait, read.fit_to_width, read.scale) == (False, False, 0.6)
    assert (read.margins.left, read.first_page_number, read.order, read.right_to_left) == (30, 5, "across", True)
    assert str(read.header.left) == "Report" and str(read.footer.center).startswith("Page ")
    assert (reopen(doc).paper, reopen(doc).locale) == ("a3", "sl_SI")


def test_named_styles(doc, table, again):
    doc.add_text_style("Warning", color="red", bold=True)
    table["A2"].style = "Warning"
    read = again()
    assert read.tables[0]["A2"].style_name == "Warning"
    assert read.document.text_styles["Warning"].bold


def test_custom_format(doc, table, again):
    look = pn.CustomNumber("Pieces", '#,##0 "pcs"')
    table["B2"].format = look
    assert again().tables[0]["B2"].format == look
    assert [f.name for f in reopen(doc).custom_formats] == ["Pieces"]


def test_password(doc, table, tmp_path):
    pytest.importorskip("cryptography")
    file = tmp_path / "secret.numbers"
    doc.save(file, password="geslo č", password_hint="town")
    with pytest.raises(pn.PasswordError, match="town"):
        pn.Document(file)
    with pytest.raises(pn.PasswordError):
        pn.Document(file, password="wrong")
    assert pn.Document(file, password="geslo č").sheets[0].tables[0].values == table.values


def test_save_in_place(doc, table, tmp_path):
    file = tmp_path / "a.numbers"
    doc.save(file)
    again = pn.Document(file)
    again.sheets[0].tables[0]["B2"] = 99
    again.save()
    assert pn.Document(file).sheets[0].tables[0]["B2"].value == 99


def test_not_a_document(tmp_path):
    file = tmp_path / "x.numbers"
    file.write_bytes(b"hello")
    with pytest.raises(pn.FormatError):
        pn.Document(file)


def test_blank_document_names_nobody(doc):
    data = b"".join(doc._files().values())
    assert b"@" not in b"".join(v for k, v in doc._files().items() if k.endswith("plist"))
    assert b"/Users/" not in data
