"""Making a chart and pointing it to the cells of a table."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import TYPE_CHECKING, Any

from ..coordinates import Area
from ..core.schema import new
from ..drawing.base import base_record
from ..formula.names import Uid
from ..formula.references import Precedent, follow
from ..values import to_seconds
from .formulas import area_of, blocks_of, chart_formula, chart_numbers, chart_reads
from .kinds import KIND_NAMES, ROUND, SERIES_TYPES, TWO_AXES, ChartKind, SeriesIn, base_kind, number_of

if TYPE_CHECKING:
    from ..sheet import Sheet
    from ..tables.cells import CellRange

Point = tuple[float, float]
_FLAGS = ("field_10002", "field_10023", "field_10024", "field_10026", "field_10027", "field_10028", "field_10029")

# The formulas of a chart stand in its graph like cells: each list has a column, each series a row.
FORMULA_LISTS = (
    "values",
    "category_names",
    "series_names",
    "value_error_bar_plus",
    "value_error_bar_minus",
    "category_error_bar_plus",
    "category_error_bar_minus",
)
_ALL, _TOTAL = 0, 255


def apply_preset(context: Any, chart: Any, number: int) -> None:
    """Give a chart all the styles of a chart preset."""
    presets = context.chart_presets
    if not 0 <= number < len(presets):
        raise ValueError(f"the document has chart styles 0 to {len(presets) - 1}")
    preset = context.store[presets[number]]
    chart.preset.id = presets[number]
    chart.style.CopyFrom(preset.chart_style)
    chart.legend_style.CopyFrom(preset.legend_style)
    for target, source in (
        ("value_axis_styles", preset.value_axis_styles),
        ("series_theme_styles", preset.series_styles),
        ("paragraph_styles", preset.paragraph_styles),
    ):
        references = getattr(chart, target)
        del references[:]
        references.extend(source)
    chart.category_axis_style.CopyFrom(preset.category_axis_style)
    del chart.series_styles.items[:]


def make_chart(
    sheet: Sheet, kind: ChartKind, data: CellRange, series_in: SeriesIn | None, at: Point, size: Point
) -> int:
    context, store = sheet._context, sheet._store
    record = new("ChartObject", placement=base_record(at, size))
    record.placement.parent.id = sheet._id
    chart = record.chart
    chart.kind = number_of(kind)
    chart.field_2 = 1
    # Measured from the middle of the chart: below the labels of the category axis.
    chart.area.position.x, chart.area.position.y = -size[0] / 2, size[1] / 2 + 22.0
    chart.area.size.width, chart.area.size.height = size[0], 20.0
    chart.field_5 = 1
    chart.field_21 = 0
    chart.field_22 = 0
    chart.field_24 = 1
    apply_preset(context, chart, 0)
    near = context.styles.identifier
    for name, field, count in (
        ("ChartSettings", "settings", 1),
        ("LegendSettings", "legend_settings", 1),
        ("AxisSettings", "value_axis_settings", len(chart.value_axis_styles)),
        ("AxisSettings", "category_axis_settings", 1),
    ):
        for _ in range(count):
            made = new(name)
            made.info.SetInParent()
            reference = store.add(made, near=near)
            target = getattr(chart, field)
            (target.add() if field == "value_axis_settings" else target).CopyFrom(reference)
    for flag in _FLAGS:
        setattr(chart, flag, 1)
    lines = context.store[chart.preset].more
    if lines.HasField("reference_line_style"):
        chart.reference_lines.default_style.CopyFrom(lines.reference_line_style)
    entity = str(uuid.uuid4()).upper()
    sources = new("ChartFormulas", uuid=entity)
    sources.counts.field_2 = 0xFFFFFFFF
    chart.formulas.CopyFrom(store.add(sources, near=context.engine.identifier))
    identifier = store.add(record, near=sheet._id).id
    context.engine.add_chart(uid_of(entity), chart.formulas.id)
    if series_in is None:
        series_in = _natural_direction(kind, data)
    fill_chart(sheet, identifier, data, series_in)
    return identifier


def _natural_direction(kind: str, data: CellRange) -> SeriesIn:
    """Pies take one slice from each row; other charts one series from each column."""
    if kind not in ROUND:
        return "columns"
    columns = data.area.columns - max(0, data.table.header_columns - data.area.left)
    return "rows" if columns <= 2 else "columns"


def fill_chart(sheet: Sheet, identifier: int, data: CellRange, series_in: SeriesIn) -> None:
    """Point a chart to a block of cells: formulas, cached values and the graph."""
    if series_in not in ("columns", "rows"):
        raise ValueError("series_in must be 'columns' or 'rows'")
    context, store, table = sheet._context, sheet._store, data.table
    chart = store.edit(identifier).chart
    kind = base_kind(KIND_NAMES[chart.kind])
    area, content = data.area, table._data
    labelled = kind not in ("scatter", "bubble")
    top = max(area.top, table.header_rows)
    left = max(area.left, table.header_columns)
    rows, columns = range(top, area.bottom + 1), range(left, area.right + 1)
    label_column = left - 1 if left > area.left else None
    if label_column is None and labelled and len(columns) > 1 and _is_text(content, rows, left):
        # Without a header column, a first column of texts serves as one.
        label_column, columns = left, range(left + 1, area.right + 1)
    label_row = top - 1 if top > area.top else None
    if not rows or not columns:
        raise ValueError(f"{data.name} holds headers only; a chart needs body cells too")
    by_rows = series_in == "rows"
    series, points = (rows, columns) if by_rows else (columns, rows)

    def place(line: int, point: int) -> tuple[int, int]:
        return (line, point) if by_rows else (point, line)

    def label(row: int | None, column: int | None) -> Any:
        return chart_formula(None if row is None or column is None else Area(row, column, row, column), content.uid)

    row_labels = [label(row, label_column) for row in rows]
    column_labels = [label(label_row, column) for column in columns]
    data_areas = [Area(*place(line, points[0]), *place(line, points[-1])) for line in series]

    sources = store.edit(chart.formulas)
    sources.counts.series = len(series)
    formulas = sources.formulas
    errors = type(formulas)()
    errors.CopyFrom(formulas)
    formulas.Clear()
    formulas.values.extend(chart_formula(a, content.uid) for a in data_areas)
    formulas.category_names.extend(row_labels)
    formulas.series_names.extend(column_labels)
    _keep_errors(formulas, errors, len(series))
    formulas.series_direction, formulas.field_10 = (1 if by_rows else 2), 0

    grid = chart.data
    old_rows = [entry.uuid for entry in grid.uuids.series]
    grid.Clear()
    row_names = [_text(content, row, label_column) for row in rows]
    column_names = [_text(content, label_row, column) for column in columns]
    names, categories = (row_names, column_names) if by_rows else (column_names, row_names)
    grid.series_names.extend(name or f"Series {i}" for i, name in enumerate(names, 1))
    grid.category_names.extend(name or f"Untitled {i}" for i, name in enumerate(categories, 1))
    for line in series:
        row = grid.series.add()
        for point in points:
            _cache(row.values.add(), content.value(*place(line, point)))
    for index in range(len(series)):
        known = old_rows[index] if index < len(old_rows) else str(uuid.uuid4()).upper()
        grid.uuids.series.add(uuid=known, index=index)
    for index in range(len(points)):
        grid.uuids.categories.add(uuid=str(uuid.uuid4()).upper(), index=index)

    chart.series_styles.count = chart.series_settings.count = len(series)
    kept = [e for e in chart.series_styles.items if e.index < len(series)]
    del chart.series_styles.items[:]
    chart.series_styles.items.extend(kept)
    themes = context.store[chart.preset].series_styles
    del chart.series_theme_styles[:]
    chart.series_theme_styles.extend(themes[i % len(themes)] for i in range(max(len(series), len(themes))))
    present = {entry.index for entry in chart.series_settings.items}
    for index in range(len(series)):
        if index not in present:
            made = new("SeriesSettings")
            made.info.SetInParent()
            _start_series(made, kind, index)
            reference = store.add(made, near=context.styles.identifier)
            chart.series_settings.items.add(index=index).object.CopyFrom(reference)

    write_graph(context, sources)
    context.engine.request_calculation()


def _keep_errors(formulas: Any, old: Any, count: int) -> None:
    """Give each series the formulas of its own error bars; 10 is the app's first value."""
    for name in FORMULA_LISTS[3:]:
        known = list(getattr(old, name))[:count]
        getattr(formulas, name).extend(known + [chart_numbers([10.0])] * (count - len(known)))


def _start_series(record: Any, kind: str, index: int) -> None:
    """Mixed charts begin with one column series; the others are lines."""
    if kind in TWO_AXES:
        values = record.values
        values.type = SERIES_TYPES.index("column" if index == 0 else "line")
        values.on_second_axis = int(kind == "two_axis" and index > 0)


def follow_lines(context: Any, moves: Any) -> None:
    """Update all charts after rows or columns of a table moved."""
    for identifier in context.store.find("ChartFormulas"):
        sources = context.store[identifier]
        changed = type(sources)()
        changed.CopyFrom(sources)
        results = [
            follow(formula, (0, 0), (0, 0), moves)
            for name in FORMULA_LISTS
            for formula in getattr(changed.formulas, name)
        ]
        if any(results):
            _label_new_points(context, changed.formulas)
            sources = context.store.edit(identifier)
            sources.CopyFrom(changed)
            write_graph(context, sources)


def _label_new_points(context: Any, formulas: Any) -> None:
    """Give rows or columns that were inserted among the points of a chart their labels."""
    by_rows = formulas.series_direction == 1
    labels = formulas.series_names if by_rows else formulas.category_names
    places = [area_of(formula, 1, 1) for formula in labels]
    known = next((place for place in places if place is not None), None)
    data = area_of(formulas.values[0], 1, 1) if formulas.values else None
    if known is None or data is None or known[0] != data[0]:
        return
    (uid, label), (_, area) = known, data
    points = range(area.left, area.right + 1) if by_rows else range(area.top, area.bottom + 1)
    if len(points) == len(labels):
        return
    del labels[:]
    for point in points:
        place = Area(label.top, point, label.top, point) if by_rows else Area(point, label.left, point, label.left)
        labels.append(chart_formula(place, uid))


def _shown(table: Any, formula: Any, with_hidden: bool) -> list[tuple[int, int]]:
    """Return the cells that a formula of a chart takes its points from.

    A whole column has its body cells only. Hidden cells count when the chart says so.
    """
    model, places = table.model, []
    skipped = (set(), set()) if with_hidden else (table.hidden_lines(0), table.hidden_lines(1))
    for area, whole_columns, whole_rows in blocks_of(formula, table.rows, table.columns):
        rows, columns = range(area.top, area.bottom + 1), range(area.left, area.right + 1)
        if whole_columns:
            rows = range(model.header_row_count, table.rows - model.footer_row_count)
        if whole_rows:
            columns = range(model.header_column_count, table.columns)
        kept = [column for column in columns if column not in skipped[1]]
        places += [(row, column) for row in rows if row not in skipped[0] for column in kept]
    return places


def refresh(context: Any, changed: set[Uid]) -> None:
    """Copy new cell values to the charts that show tables in ``changed``."""
    tables = {table.uid: table for table in context.names.tables()}

    def source(formula: Any) -> Any:
        place = area_of(formula, 1, 1)
        return None if place is None else tables.get(place[0])

    for identifier in context.store.find("ChartObject"):
        chart = context.store[identifier].chart
        if chart.formulas.id not in context.store:
            continue
        formulas = context.store[chart.formulas].formulas
        lines = [(formula, source(formula)) for formula in formulas.values]
        if not any(table and table.uid in changed for _, table in lines):
            continue
        settings = context.store[chart.settings].values
        stated = settings.HasField("skip_hidden_cells")
        with_hidden = stated and not settings.skip_hidden_cells
        grid = context.store.edit(identifier).chart.data
        for row, (formula, table) in zip(grid.series, lines, strict=False):
            places = _shown(table, formula, with_hidden) if table else []
            if not places or any(table.value(*at) is None and table.formula(*at) is not None for at in places):
                continue  # Only the app can calculate these.
            del row.values[:]
            for at in places:
                _cache(row.values.add(), table.value(*at))
        by_rows = formulas.series_direction == 1
        labels = (formulas.category_names, formulas.series_names)
        _rename(grid.series_names, labels[not by_rows], source, True)
        points = max((len(row.values) for row in grid.series), default=0)
        if points != len(grid.category_names):
            _resize(grid, points)
        _rename(grid.category_names, labels[by_rows], source, with_hidden)


def _rename(names: Any, labels: Any, source: Any, with_hidden: bool) -> None:
    texts: list[str] = []
    for formula in labels:
        table = source(formula)
        texts += [_text(table, *at) for at in _shown(table, formula, with_hidden)] if table else [""]
    if len(texts) == len(names):
        for index, text in enumerate(texts):
            if text:
                names[index] = text


def _resize(grid: Any, points: int) -> None:
    """Give a chart another number of points."""
    known = grid.uuids.categories
    del grid.category_names[points:], known[points:]
    for index in range(len(grid.category_names), points):
        grid.category_names.append(f"Untitled {index + 1}")
    for index in range(len(known), points):
        known.add(uuid=str(uuid.uuid4()).upper(), index=index)


def write_graph(context: Any, sources: Any) -> None:
    """Tell the calculation engine what the chart reads, so that it follows its cells."""
    owner, formulas = uid_of(sources.uuid), sources.formulas
    data = [item for formula in formulas.values for item in chart_reads(formula)]
    cells: list[tuple[int, int, Any]] = [(0, _ALL, data)]
    for column, name in enumerate(FORMULA_LISTS, _ALL + 1):
        listed = [chart_reads(formula) for formula in getattr(formulas, name)]
        cells += [(index, column, reads) for index, reads in enumerate(listed)]
    cells.append((0, _TOTAL, [Precedent(owner, row, column, row, column) for row, column, _ in cells]))
    context.engine.write(owner, cells, kind=2)


def _is_text(content: Any, rows: range, column: int) -> bool:
    values = [content.value(row, column) for row in rows]
    return any(isinstance(v, (str, dt.date)) for v in values) and not any(isinstance(v, (int, float)) for v in values)


def _text(content: Any, row: int | None, column: int | None) -> str:
    if row is None or column is None:
        return ""
    value = content.value(row, column)
    return "" if value is None else str(value)


def _cache(cell: Any, value: Any) -> None:
    if isinstance(value, dt.timedelta):
        cell.duration = value.total_seconds()
    elif isinstance(value, dt.date):
        cell.date = to_seconds(value)
    elif isinstance(value, (int, float)):
        cell.number = float(value)


def uid_of(entity: str) -> Uid:
    data = uuid.UUID(entity).bytes
    return int.from_bytes(data[:8], "little"), int.from_bytes(data[8:], "little")
