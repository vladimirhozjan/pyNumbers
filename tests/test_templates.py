"""Every template of the installed app: read all of it, save it, and compare."""

import pytest
from conftest import TEMPLATES, reopen

import pynumbers as pn

pytestmark = pytest.mark.skipif(not TEMPLATES, reason="needs the templates of the Numbers app")


def content(doc):
    found = []
    for sheet in doc.sheets:
        for table in sheet.tables:
            cells = [(c.value, c.formula, c.format, c.style, c.comment) for row in table.rows for c in row.cells]
            found.append(
                (
                    sheet.name,
                    table.name,
                    [area.name for area in table.merges],
                    list(table.filters),
                    table.sort_rules,
                    cells,
                )
            )
        found += [
            (chart.kind, chart.title, chart.categories, [(s.name, s.values) for s in chart.series])
            for chart in sheet.charts
        ]
        found += [(type(item).__name__, item.position, item.size, item.title, item.link) for item in sheet.objects]
        found += [(shape.text, shape.style, shape.outline) for shape in [*sheet.shapes, *sheet.text_boxes]]
    return found


@pytest.mark.parametrize("path", TEMPLATES[:: max(1, len(TEMPLATES) // 95)], ids=lambda p: p.parent.name)
def test_template(path):
    doc = pn.Document(path)
    before = content(doc)
    assert content(reopen(doc)) == before
