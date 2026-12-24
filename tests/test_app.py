"""The real Numbers app opens, calculates and keeps what the library writes. Run with --app."""

import datetime as dt
import itertools
import re
import shutil
import subprocess
import zlib
from pathlib import Path

import pytest
import settings
from conftest import png

import pynumbers as pn
from pynumbers import app, when
from pynumbers.charts.kinds import KINDS
from pynumbers.coordinates import column_name
from pynumbers.drawing.combine import OPERATIONS, _Area, pieces_of
from pynumbers.drawing.paths import bounds
from pynumbers.drawing.shapes import OUTLINES
from pynumbers.tables.grid import Grid
from pynumbers.tables.grouping import _CALCULATE, GROUPINGS, SUMMARIES
from pynumbers.tables.pivot_layout import SHOW_AS, SUMMARY_TITLES

pytestmark = pytest.mark.app
# The app has no access to the temporary folders of the system.
FOLDER = Path(__file__).parents[1] / "build" / "app-tests"


@pytest.fixture(scope="module", autouse=True)
def folder():
    FOLDER.mkdir(parents=True, exist_ok=True)
    yield
    shutil.rmtree(FOLDER)


def through_app(doc: pn.Document, name: str) -> pn.Document:
    file = FOLDER / f"{name}.numbers"
    doc.save(file)
    app.recalculate(file, timeout=30)
    return pn.Document(file)


def pdf_text(doc: pn.Document, name: str) -> str:
    """What the app shows, as text."""
    file = FOLDER / f"{name}.numbers"
    doc.save(file)
    made = app.export(file, FOLDER / f"{name}.pdf")
    command = ["pdftotext", "-layout", str(made), "-"]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


CALCULATED = [
    ("=1+2*3", 7), ("=(1+2)*3", 9), ("=-A1^2", 4), ("=50%*A2", 1.5), ("=A1&\"x\"", "2x"), ("=A1<>A2", True),
    ("=SUM(A1:A3)", 10), ("=SUM(A)", None), ("=AVERAGE(A1:A3)", 10 / 3), ("=IF(A1>1,\"a\",\"b\")", "a"),
    ("=LET(x,A1,x*x)", 4), ("=XLOOKUP(\"b\",B1:B3,A1:A3)", 3), ("=INDEX(A1:B3,2,1)", 3), ("=MATCH(5,A1:A3,0)", 3),
    ("=COUNTIF(A1:A3,\">2\")", 2), ("=ROUND(2.345,2)", 2.35), ("=LEFT(\"hello\",2)", "he"), ("=LEN(\"čšž\")", 3),
    ("=DATE(2026,2,28)+1", dt.datetime(2026, 3, 1)), ("=PMT(0.01,12,-100)", 8.884878867834170),
    ("=SUMPRODUCT(A1:A3,A1:A3)", 38), ("=TEXTJOIN(\"-\",TRUE,B1:B3)", "a-b-c"), ("=IFERROR(1/0,\"no\")", "no"),
    ("=DURATION(0,0,1)", dt.timedelta(hours=1)), ("=MAX(Other::A1:A2)", 200), ("=ISBLANK(C1)", True),
    ("=REGEX.EXTRACT(\"ab12\",\"[0-9]+\")", "12"), ("=SUM({1,2;3,4})", 10), ("=REDUCE(0,A1:A3,LAMBDA(a,b,a+b))", 10),
]  # fmt: skip


def test_formulas():
    doc = pn.Document()
    sheet = doc.sheets[0]
    sheet.tables.add("Other", [[100], [200]], header_rows=0, at=(500, 0))
    table = sheet.tables.add("T", [[2, "a"], [3, "b"], [5, "c"]], size=(len(CALCULATED), 4), header_rows=0)
    for row, (formula, _) in enumerate(CALCULATED):
        table[row, 3] = formula
    read = through_app(doc, "formulas").sheets[0].tables["T"]
    wrong = []
    for row, (formula, expected) in enumerate(CALCULATED):
        value = read[row, 3].value
        same = value == (pytest.approx(expected) if isinstance(expected, float) else expected)
        if expected is not None and (not same or isinstance(value, bool) != isinstance(expected, bool)):
            wrong.append((formula, value, expected))
    assert not wrong


def test_table_features():
    doc = pn.Document()
    sheet = doc.sheets[0]
    table = sheet.tables.add("T", [["Item", "Price"], ["a", 5], ["b", 50], ["c", 500]], header_columns=1)
    table["A2:B2"].set_style(bold=True, fill="gold")
    table["B2:B4"].highlight(pn.Rule(when.greater_than(20), fill="salmon"))
    table["B4"].comment = "Large"
    table["B2"].format = pn.Currency("EUR")
    table.filter("Price", when.greater_than(10))
    table.rows.insert(2)
    read = through_app(doc, "features").sheets[0].tables["T"]
    assert read["A2"].style.bold and read["B2"].format == pn.Currency("EUR")
    assert len(read["B5"].rules) == 1 and read["B5"].comment.text == "Large"
    assert list(read.filters) == [("B", when.greater_than(10))]


def test_names_of_rows_and_columns():
    """The app calls cells by the words in the headers."""
    doc = pn.Document()
    sheet = doc.sheets[0]
    sheet.tables.add("T", [["Item", "Price"], ["Pen", 5], ["Ink", 50]], header_columns=1)
    rows = [["=REFERENCE.NAME(T::B2)", '=INDIRECT("T::Price Ink")']] * 100
    sheet.tables.add("U", [["Name", "Value"], *rows])
    read = through_app(doc, "names").sheets[0].tables["U"]
    assert [read["A2"].value, read["B2"].value, read["B101"].value] == ["Price Pen", 50, 50]


TODAY = dt.datetime.combine(dt.date.today(), dt.time())
NUMBERS = [1, 2, 3, 4, 5, 5, 20, -6]
TEXTS = ["apple", "Banana", "cherry pie", None, "pie", "APPLE"]
DAYS = [-61, -14, -2, -1, 0, 1, 2, 14, 61]
CHECKS = [True, False, True]
SHOWN = [
    (NUMBERS, when.top(3), [4, 5, 5, 20]),
    (NUMBERS, when.bottom(2), [1, -6]),
    (NUMBERS, when.top(25, percent=True), [5, 5, 20]),
    (NUMBERS, when.above_average(), [5, 5, 20]),
    (NUMBERS, when.below_average(), [1, 2, 3, 4, -6]),
    (NUMBERS, when.duplicate(), [5, 5]),
    (NUMBERS, when.unique(), [1, 2, 3, 4, 20, -6]),
    (NUMBERS, when.between(2, 4), [2, 3, 4]),
    (NUMBERS, when.not_between(2, 5), [1, 20, -6]),
    (NUMBERS, when.equal(5), [5, 5]),
    (NUMBERS, when.not_equal(5), [1, 2, 3, 4, 20, -6]),
    (NUMBERS, when.greater_than(4), [5, 5, 20]),
    (NUMBERS, when.at_least(4), [4, 5, 5, 20]),
    (NUMBERS, when.less_than(2), [1, -6]),
    (NUMBERS, when.at_most(2), [1, 2, -6]),
    (NUMBERS, when.negative(), [-6]),
    (NUMBERS, when.positive(), [1, 2, 3, 4, 5, 5, 20]),
    (TEXTS, when.text_contains("pie"), ["cherry pie", "pie"]),
    (TEXTS, when.text_lacks("pie"), ["apple", "Banana", None, "APPLE"]),
    (TEXTS, when.text_begins_with("a"), ["apple", "APPLE"]),
    (TEXTS, when.text_ends_with("e"), ["apple", "cherry pie", "pie", "APPLE"]),
    (TEXTS, when.text_not_begins_with("a"), ["Banana", "cherry pie", None, "pie"]),
    (TEXTS, when.text_not_ends_with("e"), ["Banana", None]),
    (TEXTS, when.equal("apple"), ["apple", "APPLE"]),
    (TEXTS, when.blank(), [None]),
    (TEXTS, when.not_blank(), ["apple", "Banana", "cherry pie", "pie", "APPLE"]),
    (DAYS, when.today(), [0]),
    (DAYS, when.yesterday(), [-1]),
    (DAYS, when.tomorrow(), [1]),
    (DAYS, when.before(TODAY), [-61, -14, -2, -1]),
    (DAYS, when.after(TODAY), [1, 2, 14, 61]),
    (DAYS, when.in_last(2, "days"), [-2, -1, 0]),
    (DAYS, when.in_next(2, "weeks"), [0, 1, 2, 14]),
    (DAYS, when.exactly(2, "days", ago=True), [-2]),
    (DAYS, when.exactly(2, "weeks"), [14]),
    (DAYS, when.exactly(2, "months", ago=True), [-61]),
    (DAYS, when.sooner_than(2, "weeks", ago=True), [-61]),
    (DAYS, when.later_than(2, "days"), [14, 61]),
    (DAYS, when.in_range(1, 2, "weeks", ago=True), [-14]),
    (DAYS, when.in_range(1, 2, "days"), [1, 2]),
    (CHECKS, when.checked(), [True, True]),
    (CHECKS, when.not_checked(), [False]),
]


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="needs pdftotext")
def test_every_filter_condition():
    """The PDF shows only the rows that the app leaves visible."""
    doc = pn.Document()
    sheet = doc.sheets[0]
    for number, (values, condition, _) in enumerate(SHOWN):
        cells = [TODAY + dt.timedelta(v) for v in values] if values is DAYS else values
        rows = [["Key", "Value"], *([f"k{number}r{index}", value] for index, value in enumerate(cells))]
        table = sheet.tables.add(f"T{number}", rows, at=(number % 8 * 230, number // 8 * 300))
        if values is CHECKS:
            table["B2:B4"].format = pn.Checkbox()
        table.filter("Value", condition)
    text = pdf_text(doc, "filters")
    wrong = []
    for number, (values, condition, expected) in enumerate(SHOWN):
        visible = {int(index) for index in re.findall(rf"\bk{number}r(\d)\b", text)}
        if (found := [v for i, v in enumerate(values) if i in visible]) != expected:
            wrong.append((condition, found, expected))
    assert not wrong


def test_category_summaries():
    doc = pn.Document()
    rows = [["K", "Day", "A", "B"]] + [["xy"[i % 2], dt.datetime(2026, 1 + i, 1), i, "t"] for i in range(6)]
    table = doc.sheets[0].tables.add("T", rows)
    table.categories.group_by("K", ("Day", "quarter"), summaries={"A": "sum", "B": "count"})
    read = through_app(doc, "categories").sheets[0].tables["T"].categories
    assert [(g.value, g.rows) for g in read.groups] == [("x", [1, 3, 5]), ("y", [2, 4, 6])]
    assert [g.value for g in read.groups[0].groups] == [dt.datetime(2026, 1, 1), dt.datetime(2026, 4, 1)]


def test_references_to_groups():
    """The app recalculates formulas that name a group, and shows them as they were typed."""
    doc = pn.Document()
    rows = [["Shop", "Kind", "Sold"]] + [
        ["Ljubljana Center" if i % 2 else "Maribor", "ab"[i // 2], i] for i in range(4)
    ]
    table = doc.sheets[0].tables.add("Sales", rows)
    table.categories.group_by("Shop", "Kind", summaries={"Sold": "sum"})
    formulas = ["=Sales::Sold Maribor", "=Sales::Sold 'Ljubljana Center'::b*10"]
    out = doc.sheets[0].tables.add("Out", [[formula] for formula in formulas], header_rows=0)
    assert not doc.calculate()
    ours = [(cell.formula, cell.value) for cell in out["A"]]
    assert [value for _, value in ours] == [2, 30]
    for cell in out["A"]:
        cell.value, cell.formula = None, cell.formula  # The app has to calculate them itself.
    read = through_app(doc, "group references").sheets[0].tables["Out"]
    assert [(cell.formula, cell.value) for cell in read["A"]] == ours


def test_pivot_values():
    doc = pn.Document()
    table = doc.sheets[0].tables.add("Data", [["Shop", "Sold"], ["A", 1], ["A", 2], ["B", 4]])
    doc.sheets[0].tables.add_pivot("P", table, rows=["Shop"], values={"Sold": "sum"})
    formulas = ['=GETPIVOTDATA("Sold",P::A1)', '=GETPIVOTDATA("Sold",P::A1,"Shop","A")']
    out = doc.sheets[0].tables.add("Out", [[formula] for formula in formulas], header_rows=0)
    theirs = [cell.value for cell in through_app(doc, "pivot values").sheets[0].tables["Out"]["A"]]
    doc.calculate()
    assert [cell.value for cell in out["A"]] == theirs == [7, 3]


def shown_summaries(table):
    """What the app calculated for the group rows, column after column."""
    model = table._store[table._store[table._id].group_rows]
    grid = Grid(table._store, model.data)
    cells = [(column, row) for row, column in grid]
    return [table._data._decoded_value(grid.read(row, column)) for column, row in sorted(cells)]


def test_every_category_summary():
    doc = pn.Document()
    names = [name for name in SUMMARIES if name in _CALCULATE or name.startswith("count")]
    names = [n for n in names if n != "count_duplicates"]
    rows = [["K", *names]] + [["xy"[i % 2], *[(i * 7) % 5 + 1] * len(names)] for i in range(12)]
    table = doc.sheets[0].tables.add("T", rows)
    table.categories.group_by("K", summaries={name: name for name in names})
    expected = [group.summaries[letter] for letter in table.categories.summaries for group in table.categories.groups]
    assert shown_summaries(through_app(doc, "summaries").sheets[0].tables["T"]) == pytest.approx(expected)


def test_many_groups():
    doc = pn.Document()
    table = doc.sheets[0].tables.add("T", [["K", "V"]] + [[f"k{i % 90:02}", i] for i in range(400)])
    table.categories.group_by("K", summaries={"V": "sum"})
    expected = [group.summaries["B"] for group in table.categories.groups]
    assert shown_summaries(through_app(doc, "groups").sheets[0].tables["T"]) == expected


def test_changed_value():
    """The app calculates again what reads a changed cell of a document that it saved."""
    doc = pn.Document()
    doc.sheets[0].tables.add("T", [[1, "=A1*2", "=B1+1"]], header_rows=0)
    read = through_app(doc, "before the change")
    read.sheets[0].tables["T"]["A1"].value = 100
    assert through_app(read, "after the change").sheets[0].tables["T"].values == [[100, 200, 201]]


def test_large_and_wide_formulas():
    doc = pn.Document()
    long = [[i, "=ROW()", f"=A{i}*2"] for i in range(1, 3001)]
    doc.sheets[0].tables.add("Long", long, header_rows=0)
    wide = [[1] * 100, [f"=SUM(A1:{column_name(i)}1)" for i in range(100)]]
    doc.sheets.add("W").tables.add("Wide", wide, header_rows=0)
    read = through_app(doc, "large")
    assert read.sheets[0].tables[0].values == [[i, i, 2 * i] for i in range(1, 3001)]
    assert read.sheets[1].tables[0].values[1] == list(range(1, 101))


@pytest.mark.parametrize(
    ("column", "values", "hidden"),
    [("Key", ("a", None), [2, 3]), ("Value", (1, 2.5), [2, 3, 5]), ("Day", (dt.datetime(2025, 1, 3),), [1, 2, 4, 5]),
     ("Check", (True,), [2, 5])],
)  # fmt: skip
def test_show_only(column, values, hidden):
    doc = pn.Document()
    days = [dt.datetime(2025, 1, day) for day in range(1, 6)]
    checks = [True, False, True, True, False]
    rows = list(zip(["a", "b", "c", "a", None], [1, 2, 3, 2.5, 5], days, checks, strict=True))
    table = doc.sheets[0].tables.add("T", [["Key", "Value", "Day", "Check"], *rows])
    table.filters.show_only(column, *values)
    read = through_app(doc, f"only{column}").sheets[0].tables[0]
    assert [row.index for row in read.rows if row.hidden] == hidden


def pdf_outlines(path):
    """Return the filled outlines on a PDF page, in points from its top left corner."""
    content = path.read_bytes()
    starts = [match.end() for match in re.finditer(rb"stream\r?\n", content)]
    page = zlib.decompress(content[starts[0] :].split(b"endstream")[0]).decode("latin1").replace("\n", " ")
    height = float(re.search(r"1 1 1 sc 0 ([\d.]+) m", page)[1])
    found = []
    for part in page.split("/P <<")[1:]:
        segments, numbers = [], []
        for word in re.search(r" sc (.*?) f\*? ", part)[1].split():
            if re.fullmatch(r"[-\d.]+", word):
                numbers.append(float(word))
                continue
            if word == "re":
                x, y, across, up = numbers
                corners = [(x, y), (x + across, y), (x + across, y + up), (x, y + up)]
                segments += [(letter, [(x, height - y)]) for letter, (x, y) in zip("MLLL", corners, strict=True)]
            else:
                points = [(x, height - y) for x, y in zip(numbers[::2], numbers[1::2], strict=True)]
                segments.append((word.upper().replace("H", "Z"), points))
            numbers = []
        found.append(segments)
    return found


def test_outlines():
    """The library knows the outlines that the app draws, and combines them as the app shows them."""
    doc = pn.Document()
    shapes = doc.sheets[0].shapes
    look = {"fill": "red", "stroke": None}
    places = ((60 + i % 3 * 190, 60 + i // 3 * 150) for i in itertools.count(1))
    made = [shapes.add(kind, at=next(places), size=(100, 80), **look) for kind in OUTLINES]
    made += [
        shapes.add("rounded_rectangle", at=next(places), size=(100, 80), outline={"corner": corner}, **look)
        for corner in (5, 30, 80)
    ]
    for tail, corner in (((150, 30), 0), ((-30, 120), 20), ((130, -50), 10), ((50, -50), 45)):
        outline = {"tail": tail, "corner": corner}
        made.append(shapes.add("callout", at=next(places), size=(100, 80), outline=outline, **look))
    made += [shapes.add_from_library(name, at=next(places), **look) for name in ("Rocket", "Heart 2", "Bicycle")]
    arrow = shapes.add("right_arrow", at=next(places), size=(90, 60), **look)
    arrow.flipped, arrow.rotation = (True, False), 70
    made.append(arrow)
    for operation in OPERATIONS:
        left, top = next(places)
        star = shapes.add("star", at=(left, top), size=(90, 90), **look)
        star.rotation = 20
        bubble = shapes.add("speech_bubble", at=(left + 30, top + 20), size=(90, 60))
        made.append(shapes.combine(operation, star, bubble))
    doc.save(FOLDER / "outlines.numbers")
    drawn = pdf_outlines(app.export(FOLDER / "outlines.numbers", FOLDER / "outlines.pdf"))
    margin = 72
    for shape, segments in zip(made, drawn, strict=True):
        ours, app_box = bounds(shape._outline_on_sheet()), bounds(segments)
        assert [side - margin for side in app_box] == pytest.approx(ours, abs=0.02), shape.outline
        own, theirs = _Area(pieces_of(shape._outline_on_sheet())), _Area(pieces_of(segments))
        left, top, right, bottom = ours
        spots = [
            (left + (right - left) * (i + 0.5) / 40, top + (bottom - top) * (j + 0.5) / 40)
            for i in range(40)
            for j in range(40)
        ]
        different = sum(own.contains(x, y) != theirs.contains(x + margin, y + margin) for x, y in spots)
        assert different <= 4, shape.outline  # A quarter of a percent.


def test_guides_equation_and_model():
    model = Path("/System/Library/PrivateFrameworks/Hydra.framework/Versions/C/Resources/shaderball.usdz")
    doc = pn.Document()
    sheet = doc.sheets[0]
    sheet.vertical_guides, sheet.horizontal_guides = [120], [60, 80]
    sheet.equations.add(r"\sum_{i=1}^{n} i^2")
    if model.exists():
        sheet.models.add(model, at=(200, 0))
    read = through_app(doc, "guides").sheets[0]
    assert (read.vertical_guides, read.horizontal_guides) == ([120], [60, 80])
    assert read.equations[0].source == r"\sum_{i=1}^{n} i^2"
    assert len(read.models) == model.exists()


@pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="needs pdftoppm")
def test_instant_alpha():
    """The app shows only what is inside the outline."""
    doc = pn.Document()
    image = doc.sheets[0].images.add(png(80, 60), at=(0, 0), size=(160, 120))
    image.cutout = "M0 0 L40 0 L40 60 L0 60 Z"
    doc.save(FOLDER / "alpha.numbers")
    made = app.export(FOLDER / "alpha.numbers", FOLDER / "alpha.pdf")
    subprocess.run(["pdftoppm", "-r", "72", "-singlefile", str(made), str(FOLDER / "alpha")], check=True)
    _, size, _, pixels = (FOLDER / "alpha.ppm").read_bytes().split(b"\n", 3)
    width = int(size.split()[0])
    row = [pixels[((72 + 60) * width + 72 + x) * 3 + 1] for x in (10, 70, 90, 150)]
    assert [green < 200 for green in row] == [True, True, False, False]


def test_custom_formats():
    """The app shows values by the patterns, and a document with custom formats opens."""
    cases = [
        (pn.CustomNumber("Weight", "#,##0.0 'kg'"), 1234.56, "1,234.6 kg"),
        (pn.CustomNumber("Padded", "000.##"), 5.25, "005.25"),
        (pn.CustomNumber("Share", "0.0%"), 0.125, "12.5%"),
        (pn.CustomNumber("Thousands", "0.0'K'", scale=0.001), 1234, "1.2K"),
        (pn.CustomNumber("Money", "#,##0.00 ¤", currency="EUR"), -1234.5, "-1,234.50 €"),
        (pn.CustomNumber("Signed", "0", rules=[("<", 0, "'minus '0")]), -7, "minus 7"),
        (pn.CustomDate("Day", "d MMMM"), dt.date(2025, 3, 14), "14 March"),
        (pn.CustomText("Mail", "mailto:{}"), "a@b.c", "mailto:a@b.c"),
    ]
    doc = pn.Document()
    table = doc.sheets[0].tables.add("Formats", [[value, None] for _, value, _ in cases], header_rows=0)
    for row, (custom, _, _) in enumerate(cases):
        table[row, 0].format = custom
        table[row, 1].value = f'=A{row + 1}&""'
    read = through_app(doc, "custom").sheets[0].tables["Formats"]
    assert [read[row, 1].value for row in range(len(cases))] == [shown for _, _, shown in cases]
    assert [read[row, 0].format for row in range(len(cases))] == [custom for custom, _, _ in cases]


def test_form():
    """The app keeps a form with its table, and the records that were added."""
    doc = pn.Document()
    table = doc.sheets[0].tables.add("People", [["Name", "Age"], ["Ana", 31]])
    doc.sheets.add_form(table).add({"Name": "Bor", "Age": 28})
    form = through_app(doc, "form").sheets["People Form"]
    assert isinstance(form, pn.Form)
    assert form.table.name == "People"
    assert form.records[1] == {"Name": "Bor", "Age": 28}


def test_duplicate_sheet():
    """The app calculates a copy of a sheet from the tables of the copy."""
    doc = pn.Document()
    sheet = doc.sheets[0]
    source = sheet.tables.add("Source", [["K", "V"], *[["ab"[i % 2], i] for i in range(9)]])
    source["B10"] = "=B9*2"
    source.categories.group_by("K", summaries={"V": "sum"})
    sheet.tables.add("Other", [["=SUM(Source::V)"]], header_rows=0)
    sheet.tables.add_pivot("Pivot", sheet.tables.add("Plain", PIVOT_ROWS), rows=["Region"], values={"Units": "sum"})
    sheet.charts.add("column", source["A1:B10"])
    made = sheet.duplicate()
    made.tables["Source"]["B2"] = 1000
    first, second = through_app(doc, "duplicate").sheets
    for shown, extra in ((first, 0), (second, 1000)):
        assert shown.tables["Other"]["A1"].value == 28 + 14 + extra
        assert shown.tables["Source"]["B10"].value == 14
        assert sorted(shown_summaries(shown.tables["Source"])) == sorted([1 + 3 + 5 + 7, 0 + 2 + 4 + 6 + 14 + extra])
        assert shown.charts[0].series[0].values[0] == extra
        assert shown.tables["Pivot"].pivot.source == shown.tables["Plain"]
        assert shown.tables["Pivot"].pivot.result[-1] == ["Grand Total", 190]


PIVOT_ROWS = [["Region", "Product", "Day", "Units", "Price"]] + [
    [
        ["North", "South", "east"][i % 3],
        ["Ink", "Pen"][i // 3 % 2],
        dt.datetime(2025, 1 + i % 7, 3),
        i,
        100 - i * i % 17,
    ]
    for i in range(20)
]


def test_pivot_tables():
    """The app opens every kind of pivot table and calculates what the library did."""
    doc = pn.Document()
    source = doc.sheets[0].tables.add("S", PIVOT_ROWS)
    layouts = {
        "summaries": {"rows": ["Region"], "values": {"Units": list(SUMMARY_TITLES)}},
        "parts": {"rows": [("Day", by) for by in GROUPINGS[:3]], "values": {"Units": "sum"}},
        "more parts": {"rows": [("Day", by) for by in GROUPINGS[3:6]], "values": {"Units": "sum"}},
        "last parts": {"columns": [("Day", by) for by in GROUPINGS[6:]], "values": {"Units": "sum"}},
        "on rows": {"rows": ["Region"], "values": {"Units": ["sum", "count"]}, "values_in": "rows"},
        "names on all lines": {
            "rows": [pn.PivotField("Region", repeat_labels=True), "Product"],
            "columns": [pn.PivotField("Day", repeat_labels=True)],
            "values": {"Units": ["sum", "count"]},
        },
        "no values": {"rows": ["Region"], "columns": ["Product"]},
        "order": {
            "rows": [pn.PivotField("Region", sort_by=0, descending=True), pn.PivotField("Product", descending=True)],
            "columns": [("Day", "month")],
            "values": {"Price": "average"},
            "total_rows": False,
        },
    }
    for show_as in SHOW_AS:
        for running_in in ("Region", "Product", "Day") if "running" in show_as else (None,):
            value = pn.PivotValue("Units", show_as=show_as, running_in=running_in)
            layouts[f"{show_as} {running_in}"] = {"rows": ["Region", "Product"], "columns": ["Day"], "values": [value]}
    for name, layout in layouts.items():
        doc.sheets.add(name).tables.add_pivot(name, source, **layout)
    read = through_app(doc, "pivots")
    for name in layouts:
        made, shown = (d.sheets[name].tables[0].pivot for d in (doc, read))
        assert shown._layout == made._layout, name
        assert len(shown.result) == len(made.result), name
        for ours, theirs in zip(made.result, shown.result, strict=True):
            # What cannot be calculated is empty here, and a dash or an error in the app.
            for mine, value in zip(ours, theirs, strict=True):
                expected = mine if mine is None or isinstance(mine, (str, dt.datetime)) else pytest.approx(mine)
                assert expected == (None if value == "–" or isinstance(value, pn.CellError) else value), (
                    name,
                    ours,
                    theirs,
                )


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="needs pdftotext")
def test_collapsed_groups():
    doc = pn.Document()
    table = doc.sheets[0].tables.add("T", [["K", "V"], ["left", "v1"], ["right", "v2"], ["left", "v3"]])
    table.categories.group_by("K")
    table.categories.collapse("left")
    text = pdf_text(doc, "collapsed")
    assert "left" in text and "v2" in text
    assert "v1" not in text and "v3" not in text


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="needs pdftotext")
def test_groups_of_durations():
    doc = pn.Document()
    hours = [dt.timedelta(hours=h) for h in (1, 30, 1, 2)]
    rows = [["Time", "V"], *([value, f"v{i}"] for i, value in enumerate(hours))]
    table = doc.sheets[0].tables.add("T", rows)
    table.categories.group_by("Time")
    table.categories.collapse(hours[0])
    text = pdf_text(doc, "durations")
    assert re.findall(r"\b(1h|1d 6h|2h)\b", text) == ["1h", "1d 6h", "1d 6h", "2h", "2h"]
    assert "v1" in text and "v0" not in text and "v2" not in text


@pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="needs pdftoppm")
def test_first_matching_rule_wins():
    doc = pn.Document()
    table = doc.sheets[0].tables.add("T", [[1], [60], [600], [6000]], header_rows=0)
    limits = {1000: "#FF0000", 100: "#00FF00", 50: "#0000FF"}
    table["A1:A4"].highlight(*(pn.Rule(when.greater_than(n), fill=color) for n, color in limits.items()))
    file = FOLDER / "rules.numbers"
    doc.save(file)
    made = app.export(file, FOLDER / "rules.pdf")
    command = ["pdftoppm", "-r", "36", "-singlefile", str(made), str(FOLDER / "rules")]
    subprocess.run(command, check=True)
    pixels = (FOLDER / "rules.ppm").read_bytes()[-(3 * 10_000_000) :]
    found = [pixels.count(color * 10) for color in (b"\xff\0\0", b"\0\xff\0", b"\0\0\xff")]
    assert all(found) and max(found) < 2 * min(found)


def test_every_setting():
    """The app throws away what it does not accept, so each setting must still be there after it saves."""
    doc, parts = settings.build()
    after = through_app(doc, "settings")
    assert not settings.differences(parts, doc, after)


def test_page_setup():
    """The app keeps the page setup. A PDF export does not show it, printing does."""
    doc = pn.Document()
    doc.paper = "a5"
    page = doc.sheets[0].page
    doc.sheets[0].tables.add("T", [[1]])
    values = {
        "portrait": False, "fit_to_width": False, "scale": 0.5, "margins": pn.Padding(50, 60, 70, 80),
        "order": "across", "right_to_left": True, "first_page_number": 7, "header_inset": 20.0,
        "footer_inset": 25.0, "print_backgrounds": True, "print_comments": True,
    }  # fmt: skip
    for name, value in values.items():
        setattr(page, name, value)
    page.header.left, page.footer.right = "Left", "Right"
    read = through_app(doc, "page")
    page = read.sheets[0].page
    assert read.paper == "a5"
    assert {name: getattr(page, name) for name in values} == values
    assert (str(page.header.left), str(page.footer.right)) == ("Left", "Right")


def test_objects():
    doc = pn.Document()
    sheet = doc.sheets[0]
    data = sheet.tables.add("D", [["M", "N", "S"], ["J", 3, 5], ["F", 6, 4]], header_columns=1)
    kinds = [k for k in KINDS if k != "interactive_bubble"]
    for i, kind in enumerate(kinds):
        cells = data["B1:C3" if "scatter" in kind or "bubble" in kind else "A1:C3"]
        sheet.charts.add(kind, cells, title=kind, at=(i % 6 * 220, 200 + i // 6 * 170), size=(150, 100))
    for i, outline in enumerate(OUTLINES):
        sheet.shapes.add(outline, at=(i * 70, 1200), size=(60, 60), text=str(i))
    sheet.images.add(png(), at=(0, 1300), size=(80, 60)).crop(10, 10, 40, 40)
    sheet.groups.add(sheet.shapes.add("oval", at=(100, 1300)), sheet.shapes.add("star", at=(220, 1300)))
    sheet.lines.connect(sheet.shapes[0], sheet.shapes[1], route="curved")
    sheet.text_boxes.add("Text", at=(400, 1300))
    read = through_app(doc, "objects").sheets[0]
    assert [c.kind for c in read.charts] == kinds
    assert len(read.objects) == len(sheet.objects)


def test_export():
    doc = pn.Document()
    doc.sheets[0].tables.add("T", [["a", 1]], header_rows=0)
    file = FOLDER / "export.numbers"
    doc.save(file)
    assert app.export(file, FOLDER / "out.pdf").read_bytes().startswith(b"%PDF")
    assert app.export(file, FOLDER / "out.xlsx").stat().st_size > 1000
    assert app.export(file, FOLDER / "out.csv").read_text("utf-8").strip() in ("a,1", "a;1")
