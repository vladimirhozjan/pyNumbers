"""Every setting of the library is read back as it was set."""

import settings
from conftest import reopen

import pynumbers as pn


def test_every_setting():
    doc, parts = settings.build()
    assert not settings.differences(parts, doc, reopen(doc))


def test_size_of_a_table(table):
    table.position, table.size = (10, 20), (300, 100)
    assert [round(column.size) for column in table.columns] == [100, 100, 100]
    table.columns["A"].hidden = True
    assert table.size == (200, 100)


def test_right_to_left_table(table):
    """The app counts from the right edge then, but the position stays the left top corner."""
    table.position = 10, 20
    table.right_to_left = True
    assert table.position == (10, 20) and table._drawable.frame.position.x == 10 + table.size[0]


def test_refreshed_pivot_keeps_its_widths():
    doc = pn.Document()
    source = doc.sheets[0].tables.add("S", [["k", "v"], ["a", 1], ["b", 2]])
    pivot = doc.sheets[0].tables.add_pivot("P", source, rows=["k"], values={"v": "sum"})
    pivot.columns["A"].size, pivot.columns["B"].size = 150, 70
    source.append(["c", 3])
    pivot.pivot.refresh()
    assert [column.size for column in pivot.columns] == [150, 70]
    assert [column.size for column in doc.sheets[0].duplicate().tables["P"].columns] == [150, 70]
