# What Numbers can do, and what pynumbers covers

Checked against Numbers 16.0 for Mac.

**App**: the result was opened in the app and checked there. **Kept**: the library leaves it as it is in the document. **App only**: only the app
can do it.

## Document

| Feature | How | State |
|---|---|---|
| New, open, save, templates | `Document()`, `Document(path)`, `.save()` | App |
| Password and hint | `Document(path, password=)`, `.save(password=, password_hint=)` | App |
| Language and region | `doc.locale` | App |
| Paper size | `doc.paper` | App: printed to PDF |
| Text and character styles | `doc.add_text_style()`, `doc.text_styles` | App |
| Custom data formats | `CustomNumber`, `CustomDate`, `CustomText` | App |
| Export to PDF, Excel, CSV | `pn.app.export()`, needs the app | App |
| Shared editing, activity, change history | live in iCloud, not in the document | Kept |
| Window state | | Kept |
| Automatic text replacement, spelling | settings of the app or the Mac, not of a document | App only |

## Sheets and pages

| Feature | How | State |
|---|---|---|
| Add, rename, move, delete, hide | `doc.sheets`, `sheet.name`, `sheet.hidden` | App |
| Tab colour, background | `sheet.tab_color`, `sheet.background` | App |
| Orientation, scale, margins, page order, numbering, direction | `sheet.page` | App: printed to PDF |
| Headers and footers, page numbers | `sheet.page.header.left = ...` | App: printed to PDF |
| Duplicate a sheet with all that is on it | `sheet.duplicate()` | App |
| Forms (iPhone and iPad) | `doc.sheets.add_form()` | App |
| Alignment guides | `sheet.horizontal_guides`, `.vertical_guides` | App |

## Tables

| Feature | How | State |
|---|---|---|
| Size, rows and columns: insert, delete, move, hide, resize | `table.rows`, `table.columns`, `table.size` | App |
| Columns from right to left | `table.right_to_left` | App |
| Header and footer rows and columns, freeze, repeat | `table.header_rows`, ... | App |
| Name, title, caption, style presets, grid lines, outline, alternating rows | `table.name`, `.style_preset`, ... | App |
| Merge and split | `table["A1:B2"].merge()` | App |
| Sort | `table.sort()` | App |
| Filters, all conditions but one | `table.filter("B", when.top(3))` | App |
| Filter by a list of values (quick filter) | `table.filters.show_only("B", ["x", "y"])` | App |
| Filter "is a formula" | does not work in the app either: it hides every row | Kept |
| Categories: five levels, dates by nine units, 18 summaries, collapse | `table.categories` | App |
| Categories by a duration | the same | App |
| Pivot tables: make, change, refresh; totals, sorting, show as percentage, rank, running total | `sheet.tables.add_pivot()`, `table.pivot` | App |
| Duplicate a table | `table.duplicate()` | App |

## Cells

| Feature | How | State |
|---|---|---|
| Text, number, date, duration, true or false | `cell.value` | App |
| Rich text, links, lists, tabs, columns | `RichText` | App |
| Number, currency, percentage, fraction, scientific, base, date, duration, text | `cell.format = Currency("EUR")` | App |
| Checkbox, stars, slider, stepper, pop-up menu | `cell.format = PopUp([...])` | App |
| Font, colour, alignment, wrapping, padding, fill, gradient, picture fill | `cell.set_style()` | App |
| Borders | `cells.set_border()`; Numbers itself removes them in pivot tables and tables with categories | App |
| Conditional highlighting, several rules | `cells.highlight(Rule(...), ...)` | App |
| The text that a cell shows | `cell.text` | App |
| Comments with replies | `cell.comment` | App |

## Formulas

| Feature | How | State |
|---|---|---|
| All functions, arithmetic and comparison operators, arrays, `LET`, `LAMBDA`, `A1#`, `@` | `cell.formula = "=SUM(B)"` | App |
| References to cells, ranges, rows, columns, header names, other tables and sheets | | App |
| References follow inserted, deleted and moved lines | | App |
| References to a group of a table with categories | `=Sales::$Sold $North::Pens (Sum)` | App |
| Results that fill other cells | `cell.spilled_from`; after inserting lines they are blank until the next calculation | App |
| Calculate without the app | `doc.calculate()` | App: compared on over 9,500 formulas |
| Stock prices and currency rates | `doc.calculate(stocks=, rates=)`: you give them, the app asks its service | App |

`doc.calculate()` reads and writes texts in the language of the document, as the app does: decimal marks, dates, names
of months, currencies, `TRUE`. Compared in 16 languages and regions. It takes a few ways to write a date that the app
refuses, such as `3.6.2024` in British English, and refuses a few that the app misreads, such as `3/6/24` in Hungarian,
which the app takes for the year 3. The last of the 15 digits can differ in some statistical and financial functions.
Messages of errors are not saved; the app writes its own.

Not read from existing documents: the intersection of two ranges (a space between them), and colours stored as gray or
CMYK.

Python has no February 29 in the years 1500, 1400 and the like, which the Julian calendar has; it becomes March 1.

## Charts

| Feature | How | State |
|---|---|---|
| 27 kinds: 2D, 3D and interactive | `sheet.charts.add("column", cells)`; the app draws no hole in a 3D donut | App |
| Title, legend, fonts, background, border, gaps, presets | `chart.title`, ... | App |
| Axes: limits, steps, scale, format, grid lines, tick marks | `chart.value_axis` | App |
| Series: fill, line, symbols, labels, second axis | `chart.series[0]` | App |
| Trend lines, error bars, reference lines | `series.set_trend_line()`, ... | App |

## Objects

| Feature | How | State |
|---|---|---|
| Basic shapes, own shapes from an SVG path | `sheet.shapes.add()`, `.add_path()` | App |
| The library of 700 ready shapes | `sheet.shapes.add_from_library("Cat")`, on a Mac with Numbers | App |
| Text boxes, lines, line ends, connection lines | `sheet.text_boxes`, `sheet.lines` | App |
| Combine, subtract, intersect, exclude shapes | `sheet.shapes.combine()` | App |
| Pictures: crop, mask, replace | `sheet.images` | App |
| Picture adjustments | `image.adjustments`; stored, the app draws them when a slider is changed there | App |
| Instant Alpha | `image.make_transparent(at=(5, 5))` | App |
| Galleries, film, sound, web video | `sheet.galleries`, `.movies`, `.sounds`, `.web_videos` | App |
| 3D models, equations | need a picture of the result as well | App |
| Freehand drawings | `sheet.drawings` | App |
| Groups, order, lock, rotation, shadow, reflection, opacity, link, description, title, caption | `item.locked`, ... | App |
