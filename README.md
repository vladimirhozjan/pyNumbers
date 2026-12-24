# pynumbers

Read, edit and create Apple Numbers documents in Python. It works on any platform and does not need the
Numbers app.

```python
import pynumbers as pn

doc = pn.Document()
costs = doc.sheets[0].tables.add(
    "Costs",
    [
        ["Item", "Price", "Count"],
        ["Paper", 12.5, 4],
        ["Ink", 30, 2],
    ],
)
costs.append(["Total", "=SUM(B2:B3)", "=SUM(C2:C3)"])
costs["B2:B4"].format = pn.Currency("EUR")
costs["A4:C4"].set_style(bold=True, fill="lightyellow")
doc.save("costs.numbers")
```

## Install

    pip install pynumbers
    pip install "pynumbers[crypto]"  # also open and save documents with a password

Python 3.11 or newer.

## Read

```python
doc = pn.Document("costs.numbers")
for sheet in doc.sheets:
    for table in sheet.tables:
        print(sheet.name, table.name, table.values)

table = doc.sheets["Sheet 1"].tables["Costs"]
print(table["B2"].value, table["B4"].formula, table["B2"].style.bold)
```

Cells are addressed as in Numbers: `table["B2"]`, `table["A2:C4"]`, `table["B"]`, or `table[1, 1]` counted from 0.
A column answers to its title too: `table["Price"]`. To find a row by a value:

```python
ink = next(row for row in table.rows if row["Item"].value == "Ink")
ink["Price"].value = 32
```

## Formulas

Formulas are written with English names, commas between arguments and a decimal point, in documents of any language:
`=SUM(B2:B9, 1.5)`, `=Sheet 2::Costs::B4`. `=SUM(Price)` takes the whole column, so it also counts rows added later.

A new formula has no value until something calculates it. Numbers does when it opens the document, and so does the
library, without the app:

```python
doc = pn.Document("costs.numbers")
costs = doc.sheets[0].tables["Costs"]
doc.calculate()
print(costs["B4"].value, costs["B4"].text)  # 42.5 €42.50
```

Stock prices and currency rates come from a service of the app. For the library, you give them. `calculate()` returns
the cells that miss one:

```python
shares = doc.sheets[0].tables.add("Shares", [["AAPL", '=STOCK(A1) * CURRENCY("USD", "EUR")']], header_rows=0)
missing = doc.calculate(stocks={"AAPL": 342.43}, rates={("USD", "EUR"): 0.94})
```

On a Mac with Numbers, the app itself can calculate a document or export it:

```python no-run
pn.app.recalculate("costs.numbers")
pn.app.export("costs.numbers", "costs.pdf")  # or .xlsx, .csv
```

## Tables

```python
from pynumbers import when

rows = [["Region", "Sales"], ["North", 120], ["South", 80], ["West", 45]]
sales = doc.sheets.add("Sales").tables.add("Sales", rows)

sales["A2"].comment = "Check this"
sales["B2:B4"].highlight(pn.Rule(when.greater_than(100), fill="salmon", bold=True))
sales.filter("Sales", when.top(10))
sales.sort("Sales", descending=True)
sales.categories.group_by("Region", summaries={"Sales": "sum"})
sales.rows.insert(2)
sales.columns["A"].size = 120
```

A pivot table is made from another table:

```python
by_region = sales.sheet.tables.add_pivot("By region", sales, rows=["Region"], values={"Sales": ["sum", "average"]})
sales["B2"] = 200
by_region.pivot.refresh()
```

Also: `sales.filters.show_only("Region", "North")`, `sales.sheet.duplicate()`, `doc.sheets.add_form(sales)`.

Rows can be dicts, as they come from JSON or a database. The keys become the header:

```python
import datetime as dt

orders = doc.sheets.add("Orders").tables.add(
    "Orders",
    [
        {"Day": dt.date(2026, 1, 5), "Customer": "Ana", "Sum": 120},
        {"Day": dt.date(2026, 2, 9), "Customer": "Bor", "Sum": 80},
    ],
)
orders.append({"Day": dt.date(2026, 2, 11), "Sum": 45})
orders.freeze_header_rows = True
orders.sort("Customer", "Sum", descending=[False, True])
orders.categories.group_by(("Day", "month"), summaries={"Sum": "sum"})
orders.categories.collapse("January 2026")

by_quarter = orders.sheet.tables.add_pivot(
    "Shares",
    orders,
    rows=["Customer"],
    columns=[("Day", "quarter")],
    values=[pn.PivotValue("Sum"), pn.PivotValue("Sum", show_as="percent_of_total")],
)
print(by_quarter.pivot.result)
```

## Formats, controls, borders and comments

```python
form = doc.sheets.add("Form").tables.add(
    "Form",
    [
        ["Day", "Time", "Done", "Stars", "Status"],
        [dt.date(2026, 3, 14), dt.timedelta(hours=1, minutes=30), True, 4, "New"],
    ],
)
form["A2"].format = pn.Date("d. M. yyyy")
form["B2"].format = pn.Duration("hours", "minutes", "long")
form["C2"].format = pn.Checkbox()
form["D2"].format = pn.Rating()
form["E2"].format = pn.PopUp(["New", "Open", "Closed"])
form["A2:E2"].set_border(top=pn.Stroke("gray", 1), bottom="black")
form["A2"].comment = "Is the day right?"
form["A2"].comment.reply("Yes")
form.append([pn.RichText().add("Web page", link="https://example.com")])
```

Like the app, controls accept any value: 9 shows as five stars, and a text that a pop-up menu does not list stays in
the cell.

## Print

```python
page = form.sheet.page
page.portrait = False
page.header.left = "Orders"
page.footer.center = pn.RichText("Page ").add(field="page_number").add(" of ").add(field="page_count")
doc.paper = "a4"
```

## Language

A document has a language and region. Formulas read and write numbers, dates and currencies its way:

```python
slovenian = pn.Document()
slovenian.locale = "sl_SI"
table = slovenian.sheets[0].tables.add("T", [['="1,5" * 2', "=MONTHNAME(3)"]], header_rows=0)
slovenian.calculate()
print(table.values)  # [[3, 'marec']]
```

## Charts

```python
chart = sales.sheet.charts.add("column", sales["A1:B5"], title="Sales by region", at=(400, 0))
chart.value_axis.minimum = 0
chart.series[0].fill = "teal"
chart.add_reference_line("average")

lines = sales.sheet.charts.add("line", sales["A1:B5"], at=(400, 360))
lines.series[0].stroke = pn.Stroke("crimson", 2)  # lines have a stroke, columns a fill
lines.legend_frame = (20, 270, 300, 24)  # left, top, width, height inside the chart
```

In a pie, every slice is a series:

```python
pie = sales.sheet.charts.add("pie", sales["A1:B5"], at=(400, 720), series_in="rows")
for part in pie.series:
    part.value_labels, part.label_format = True, pn.Percentage(0)
```

## Shapes, pictures and text

```python
sheet = doc.sheets.add("Drawing")
start = sheet.shapes.add("oval", at=(50, 50), size=(120, 60), text="Start", fill="gold")
end = sheet.shapes.add("rounded_rectangle", at=(300, 50), size=(120, 60), text="End")
sheet.lines.connect(start, end, route="curved")
sheet.shapes.combine(
    "subtract",
    sheet.shapes.add("rectangle", at=(450, 50), size=(80, 80)),
    sheet.shapes.add("oval", at=(490, 90), size=(80, 80)),
)
sheet.text_boxes.add(pn.RichText("Hello ").add("world", bold=True, color="red"), at=(50, 150))
points = pn.RichText().paragraph("First", list="bullet").paragraph("Second", list="bullet")
sheet.text_boxes.add(points, at=(250, 150))
doc.save()
```

```python no-run
photo = sheet.images.add("photo.jpg", at=(50, 250), size=(200, 150))
photo.set_style(shadow=pn.Shadow())
photo.rotation = 10
photo.make_transparent(at=(5, 5))  # clears the background, like Instant Alpha
sheet.shapes.add_from_library("Cat", at=(300, 250))  # the shapes of the app, on a Mac with Numbers
```

## More

- [docs/FEATURES.md](https://github.com/vladimirhozjan/pyNumbers/blob/main/docs/FEATURES.md) lists everything that Numbers can do and how far the library covers it.
- What the library does not understand it keeps as it is, so an edited document loses nothing.
- Tests: `pytest`, and `pytest --app` on a Mac to check the results in the real app.
- The records of a document are described in [format](https://github.com/vladimirhozjan/pyNumbers/blob/main/format). After a change there, run `python tools/build_format.py`.

## License

pynumbers is under the [MIT license](https://github.com/vladimirhozjan/pyNumbers/blob/main/LICENSE). The licence of the language data that it contains is in
[THIRD_PARTY_LICENSES.txt](https://github.com/vladimirhozjan/pyNumbers/blob/main/src/pynumbers/THIRD_PARTY_LICENSES.txt).

This project is not made, endorsed or supported by Apple. Numbers is a trademark of Apple Inc.
