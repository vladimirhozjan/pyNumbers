"""Every setting of the library with a value that is not the default, for the test that sends them through the app."""

from dataclasses import fields

from conftest import png

import pynumbers as pn

LOOK = {
    "fill": pn.Gradient("red", "blue", angle=30),
    "stroke": pn.Stroke("green", 3, "dashed"),
    "opacity": 0.5,
    "shadow": pn.Shadow("black", 40, 6, 5, 0.6),
    "reflection": 0.4,
}
CHARACTER = {
    "font": "Courier", "size": 17, "bold": True, "italic": True, "underline": "double", "strikethrough": "triple",
    "color": "red", "text_background": "yellow", "script": "super", "baseline_shift": 2.0, "character_spacing": 0.1,
    "ligatures": "all", "capitalization": "small", "text_outline": pn.Stroke("blue", 1),
    "text_shadow": pn.Shadow("black", 45, 3, 2, 0.5), "language": "sl",
}  # fmt: skip
PARAGRAPH = {
    "align": "right", "indent": 11, "first_line_indent": 23, "right_indent": 7, "space_before": 5, "space_after": 6,
    "line_spacing": 1.5, "tabs": (pn.Tab(50, "decimal", "."), pn.Tab(90)), "paragraph_background": "lightgreen",
    "hyphenate": True,
}  # fmt: skip
PARAGRAPH_OUTSIDE_CELLS = {"rule": pn.Stroke("red", 2), "rule_position": "both"}
CELL = {"fill": "orange", "valign": "bottom", "wrap": False, "padding": 9}
SHAPE_TEXT = {"valign": "bottom", "padding": 13, "columns": 2, "shrink_to_fit": True}

DRAWABLE = {
    "position": (31, 47), "rotation": 25, "keep_proportions": True, "link": "https://example.com",
    "description": "Described", "comment": "Noted", "title": "Titled", "caption": "Captioned", "locked": True,
}  # fmt: skip
TABLE = {
    "header_rows": 2, "header_columns": 2, "footer_rows": 1, "freeze_header_rows": False,
    "freeze_header_columns": False, "repeat_header_rows": False, "repeat_header_columns": False, "name": "Renamed",
    "name_visible": False, "alternating_rows": True, "alternating_fill": "pink",
    "fit_rows_to_content": False, "right_to_left": True,
    "outline": pn.Stroke("red", 3), "caption": "Captioned", "locked": True, "size": (300, 200), "position": (31, 47),
    "comment": "Noted", "description": "Described",
}  # fmt: skip
SHEET = {
    "name": "Named", "vertical_guides": [40.0], "horizontal_guides": [60.0], "background": "orange", "tab_color": "red",
}  # fmt: skip
PAGE = {
    "portrait": False, "fit_to_width": False, "scale": 0.5, "margins": pn.Padding(50, 60, 70, 80), "order": "across",
    "right_to_left": True, "first_page_number": 7, "header_inset": 20.0, "footer_inset": 25.0,
    "print_backgrounds": False, "print_comments": True,
}  # fmt: skip
CHART = {
    "title": "Chart title", "legend": True, "legend_frame": (20.0, 10.0, 120.0, 25.0), "column_gap": 33,
    "category_gap": 77, "corner_radius": 0.5, "background": "ivory", "border": pn.Stroke("blue", 2),
    "shows_hidden_cells": True, "caption": "Captioned", "locked": True,
}  # fmt: skip
VALUE_AXIS = {
    "title": "Values", "label_angle": 30, "line": True, "minimum": 1, "maximum": 50, "steps": 7, "minor_steps": 3,
    "scale": "logarithmic", "format": pn.Number(2), "gridlines": pn.Stroke("red", 2),
    "minor_gridlines": pn.Stroke("green", 1), "tick_marks": "inside",
}  # fmt: skip
CATEGORY_AXIS = {"title": "Names", "label_angle": 45, "line": False, "labels": True, "gridlines": pn.Stroke("blue", 1)}
SERIES = {
    "fill": "purple", "stroke": pn.Stroke("black", 2), "shadow": pn.Shadow("black", 40, 6, 5, 0.6), "opacity": 0.5,
    "value_labels": True, "label_format": pn.Percentage(1),
}  # fmt: skip
LINE_SERIES = {"symbol": "diamond", "symbol_size": 14, "curved": True}


def build() -> tuple[pn.Document, dict[str, tuple]]:
    """Return a document with everything, and for each part how to find it and what it was set to."""
    doc, parts = pn.Document(), {}
    doc.paper = "a5"
    sheet = doc.sheets[0]

    def add(name, find, settings):
        target = find(doc)
        for setting, value in settings.items():
            setattr(target, setting, value)
        parts[name] = find, settings

    def style(name, find, settings, how="set_style"):
        getattr(find(doc), how)(**settings)
        parts[name] = (lambda d: find(d).style), settings

    cells = sheet.tables.add("Data", [["", "x", "y"], ["a", 1, 4], ["b", 2, 5], ["c", 3, 6]], at=(0, 0))
    sheet.tables.add("T", [[1, 2, 3, 4] for _ in range(6)], at=(0, 200))
    add("table", lambda d: d.sheets[0].tables[1], TABLE)
    style("cell", lambda d: d.sheets[0].tables[0]["B2"], CELL | PARAGRAPH)
    style("cell text", lambda d: d.sheets[0].tables[0]["C2"], CHARACTER)
    style("line height", lambda d: d.sheets[0].tables[0]["C3"], {"line_height": 31})
    add("row", lambda d: d.sheets[0].tables[0].rows[1], {"size": 44})
    add("column", lambda d: d.sheets[0].tables[0].columns["C"], {"size": 133, "hidden": True})

    shape = sheet.shapes.add("rectangle", at=(0, 0), size=(150, 90), text="Shape")
    add("shape", lambda d: d.sheets[0].shapes[0], DRAWABLE | {"size": (160, 80), "flipped": (True, False)})
    shape.locked = False
    style("shape look", lambda d: d.sheets[0].shapes[0], LOOK | SHAPE_TEXT)
    shape.locked = True
    text = pn.RichText("Look ", **CHARACTER).paragraph("Lines ", **PARAGRAPH, **PARAGRAPH_OUTSIDE_CELLS)
    text.paragraph("Item", list="bullet", level=2).add("link", link="https://example.com")
    sheet.text_boxes.add("", at=(0, 400), size=(200, 200))
    add("text", lambda d: d.sheets[0].text_boxes[0], {"text": text})
    line = sheet.lines.add((0, 0), (100, 100))
    add("line", lambda d: d.sheets[0].lines[0], {"start_mark": "circle", "end_mark": "arrow"})
    assert line is not None
    photo = sheet.images.add(png(20, 10), at=(200, 0), size=(100, 50))
    names = [field.name for field in fields(pn.Adjustments) if field.default == 0]
    sliders = {name: at / 11 for at, name in enumerate(names, 1) if name != "enhance"}
    adjusted = pn.Adjustments(**sliders | {"bottom_level": 0.1, "top_level": 0.9, "enhance": True})
    add("image", lambda d: d.sheets[0].images[0], DRAWABLE | {"adjustments": adjusted, "locked": False})
    style("image look", lambda d: d.sheets[0].images[0], {k: v for k, v in LOOK.items() if k != "fill"})
    photo.locked = True
    parts["image"] = parts["image"][0], parts["image"][1] | {"locked": True}

    for kind, extra in (("column", {}), ("line", LINE_SERIES)):
        sheet.charts.add(kind, cells["A1:C4"], at=(300, 300), size=(300, 200))
        at = len(sheet.charts) - 1
        chart = CHART if kind == "column" else {"legend": False, "background": pn.Gradient("red", "blue")}
        add(f"{kind} chart", lambda d, at=at: d.sheets[0].charts[at], chart)
        add(f"{kind} value axis", lambda d, at=at: d.sheets[0].charts[at].value_axis, VALUE_AXIS)
        add(f"{kind} category axis", lambda d, at=at: d.sheets[0].charts[at].category_axis, CATEGORY_AXIS)
        look = SERIES | extra if kind == "column" else {"stroke": pn.Stroke("red", 4)} | extra
        add(f"{kind} series", lambda d, at=at: d.sheets[0].charts[at].series[0], look)
    more = (
        ("pie", {"start_angle": 77}, {"explosion": 0.3, "name_labels": True}),
        ("donut", {"hole_size": 0.7}, {}),
        ("stacked_column", {"total_labels": True}, {}),
        ("column_3d", {"rotation_3d": (30, 40), "depth_3d": 0.5}, {}),
        ("mixed", {}, {"type": "area"}),
        ("two_axis", {}, {"on_second_axis": True}),
    )
    for kind, settings, series in more:
        sheet.charts.add(kind, cells["A1:C4"], at=(300, 600), size=(300, 200))
        at = len(sheet.charts) - 1
        add(f"{kind} chart", lambda d, at=at: d.sheets[0].charts[at], settings)
        add(f"{kind} series", lambda d, at=at: d.sheets[0].charts[at].series[0], series)

    add("page", lambda d: d.sheets[0].page, PAGE)
    add("sheet", lambda d: d.sheets[0], SHEET)
    doc.sheets.add("Hidden")
    add("other sheet", lambda d: d.sheets[1], {"hidden": True})
    add("document", lambda d: d, {"paper": "a5"})
    return doc, parts


def differences(parts, before: pn.Document, after: pn.Document) -> list[str]:
    found = []
    for name, (find, settings) in parts.items():
        for setting in settings:
            old, new = getattr(find(before), setting), getattr(find(after), setting)
            old, new = getattr(old, "paragraphs", old), getattr(new, "paragraphs", new)
            if old != new:
                found.append(f"{name}: {setting} was {old!r}, the app made it {new!r}")
    return found
