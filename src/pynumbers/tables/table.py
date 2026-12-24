"""Table: rows, columns and the features of a table as a whole."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, overload

from ..coordinates import MAX_COLUMNS, MAX_ROWS, Area, column_index, column_name, parse_area
from ..core.checks import hint
from ..drawing.base import Drawable
from ..graphics import FillLike, Stroke, StrokeLike, fill_from_record, fill_to_record, parse_fill
from ..when import Condition
from .categories import Categories, group_rows, is_grouped
from .cells import Cell, CellRange
from .data import Input, Value
from .filters import Filters
from .pivot import Pivot

if TYPE_CHECKING:
    from ..sheet import Sheet

Address = str | tuple[int, int]
Row = Sequence[Input] | Mapping[str, Input]
_GRIDLINES = {
    # part: (switch in the table style, stroke fields)
    "horizontal": ("field_34", ("field_60",)),
    "vertical": ("field_33", ("field_61",)),
    "header_columns": ("field_42", ("field_52",)),
    "header_rows": ("field_43", ("field_49",)),
    "footer_rows": ("field_44", ("field_57",)),
}


class Line:
    """A row or a column: its size and whether it is hidden."""

    __slots__ = ("_axis", "index", "table")

    def __init__(self, table: Table, axis: int, index: int) -> None:
        self.table = table
        self.index = index
        self._axis = axis

    def __getitem__(self, key: int | str) -> Cell:
        """One cell: ``row["Price"]``, ``row[1]`` or, in a column, ``column[2]``, counted from 0."""
        if self._axis == 0:
            return self.table[self.index, self.table._column(key)]
        return self.table[int(key), self.index]

    @property
    def cells(self) -> CellRange:
        table, last = self.table, self.index
        if self._axis == 0:
            return CellRange(table, Area(self.index, 0, last, table.column_count - 1))
        return CellRange(table, Area(0, self.index, table.row_count - 1, last))

    @property
    def values(self) -> list[Value]:
        return [cell.value for cell in self.cells]

    @property
    def size(self) -> float:
        """Height of a row or width of a column, in points."""
        header = self.table._data.line(self._axis, self.index)
        if header is not None and header.size:
            return header.size
        model = self.table._data.model
        return round(model.default_row_height if self._axis == 0 else model.default_column_width, 3)

    @size.setter
    def size(self, points: float | None) -> None:
        if points is not None and points < 0:
            raise ValueError("a size cannot be negative")
        self.table._data.edit_line(self._axis, self.index).size = points or 0

    @property
    def hidden(self) -> bool:
        """Hidden by hand or by a filter."""
        return self.index in self.table._data.hidden_lines(self._axis)

    @hidden.setter
    def hidden(self, value: bool) -> None:
        self.table._data.set_hidden(self._axis, self.index, value)

    def __repr__(self) -> str:
        name = f"row {self.index + 1}" if self._axis == 0 else f"column {column_name(self.index)}"
        return f"<{name} of {self.table.name!r}>"


class Lines(Sequence[Line]):
    """All rows or all columns. ``table.columns["B"].size = 120``, ``table.rows[0].hidden = True``."""

    __slots__ = ("_axis", "_table")

    def __init__(self, table: Table, axis: int) -> None:
        self._table = table
        self._axis = axis

    def __len__(self) -> int:
        return (self._table.row_count, self._table.column_count)[self._axis]

    def __getitem__(self, key: int | str) -> Line:  # type: ignore[override]
        if isinstance(key, str):
            key = self._table._column(key) if self._axis else int(key) - 1
        index = key + len(self) if key < 0 else key
        if not 0 <= index < len(self):
            raise IndexError(f"the table has {len(self)} {'columns' if self._axis else 'rows'}")
        return Line(self._table, self._axis, index)

    def insert(self, at: int | str, count: int = 1) -> None:
        """Insert empty lines before ``at``. Formulas everywhere follow the cells they point to."""
        index = self._table._column(at) if self._axis and isinstance(at, str) else int(at)
        if not 0 <= index <= len(self) or count < 1:
            raise IndexError("insert at a position inside the table, with a count of 1 or more")
        limit = MAX_COLUMNS if self._axis else MAX_ROWS
        if len(self) + count > limit:
            raise ValueError(f"Numbers allows {limit} {'columns' if self._axis else 'rows'}")
        order: list[int | None] = list(range(len(self)))
        order[index:index] = [None] * count
        self._table._data.restructure(self._axis, order)

    def delete(self, at: int | str, count: int = 1) -> None:
        """Delete lines with their cells. References to them become errors, as in the app."""
        index = self[at].index
        if count < 1 or index + count > len(self):
            raise IndexError("the lines to delete must be inside the table")
        if count == len(self):
            raise ValueError("a table keeps at least one row and one column")
        order: list[int | None] = [i for i in range(len(self)) if not index <= i < index + count]
        self._table._data.restructure(self._axis, order)

    def move(self, source: int | str, to: int | str) -> None:
        """Move one line so that it ends up at position ``to``."""
        order: list[int | None] = list(range(len(self)))
        order.insert(self[to].index, order.pop(self[source].index))
        self._table._data.restructure(self._axis, order)


class Table(Drawable):
    """A table on a sheet.

    >>> table["A1"].value = "Item"                 # one cell
    >>> table["A2:C4"].set_style(bold=True)        # a block
    >>> table["C"].format = Currency("EUR")        # a column
    >>> table[0, 2].value                          # by (row, column) from 0
    """

    __slots__ = ("_data",)

    def __init__(self, sheet: Sheet, identifier: int) -> None:
        super().__init__(sheet, identifier)
        self._data = self._context.names.data_of(identifier)

    # -- cells ------------------------------------------------------------------

    @overload
    def __getitem__(self, address: tuple[int, int]) -> Cell: ...
    @overload
    def __getitem__(self, address: str) -> Any: ...
    def __getitem__(self, address: Address) -> Any:
        """Return a :class:`Cell` for ``"B3"`` or ``(2, 1)``, else a :class:`CellRange`.

        ``"B2:C9"`` is a block and ``"B"`` a column, which its title names too: ``"Price"``.
        """
        rows, columns = self.row_count, self.column_count
        if isinstance(address, tuple) and not all(isinstance(part, int) for part in address):
            raise TypeError(f"address a cell as 'B3' or (row, column) in whole numbers, not {address!r}")
        if isinstance(address, str):
            area = self._area(address)
            single = ":" not in address and any(c.isdigit() for c in address) and area.rows == area.columns == 1
        else:
            row, column = (i + n if i < 0 else i for i, n in zip(address, (rows, columns), strict=True))
            area, single = Area(row, column, row, column), True
        if area.top < 0 or area.left < 0 or area.bottom >= rows or area.right >= columns:
            raise IndexError(f"{address!r} is outside the table, which has {rows} rows and {columns} columns")
        return Cell(self, area.top, area.left) if single else CellRange(self, area)

    def _area(self, address: str) -> Area:
        rows, columns = self.row_count, self.column_count
        try:
            area = parse_area(address, rows, columns)
        except ValueError:
            area = None
        if area is None or area.bottom >= rows or area.right >= columns:
            column = self._titled(address)
            if column >= 0:
                return Area(0, column, rows - 1, column)
            if area is None or address.isalpha():
                reason = f"that is neither an address nor a column title{self._near(address)}"
                raise IndexError(f"the table has no cells {address!r}: {reason}")
        return area

    def __setitem__(self, address: Address, value: Any) -> None:
        """``table["A1"] = 5`` sets a value; ``table["A1:B2"] = [[1, 2], [3, 4]]`` a block."""
        target = self[address]
        if isinstance(target, Cell):
            target.value = value
        else:
            target.values = value

    def __iter__(self) -> Iterator[list[Value]]:
        """Go through the rows as lists of values."""
        read, columns = self._data.value, range(self.column_count)
        for row in range(self.row_count):
            yield [read(row, column) for column in columns]

    @property
    def cells(self) -> CellRange:
        """All cells."""
        return CellRange(self, Area(0, 0, self.row_count - 1, self.column_count - 1))

    @property
    def body(self) -> CellRange:
        """The cells between the headers and the footer."""
        last = self.row_count - self.footer_rows - 1
        return CellRange(self, Area(self.header_rows, self.header_columns, last, self.column_count - 1))

    @property
    def values(self) -> list[list[Value]]:
        return list(self)

    def write(self, rows: Iterable[Sequence[Input]], at: str = "A1") -> None:
        """Write a block of rows. The table grows when it is too small. The fast way to fill a table."""
        block = _lists(rows)
        if not block:
            return
        area = parse_area(at, self.row_count, self.column_count)
        self.resize(
            max(self.row_count, area.top + len(block)),
            max(self.column_count, area.left + max(map(len, block))),
        )
        self._data.write_rows(area.top, area.left, block)

    def append(self, *rows: Row) -> None:
        """Add rows below the last body row, above the footer: lists, or dicts by column titles."""
        rows = tuple(self._by_title(row) if isinstance(row, Mapping) else row for row in rows)
        _lists(rows)
        at = self.row_count - self.footer_rows
        if self.footer_rows:
            self.rows.insert(at, len(rows))
        self.write(rows, f"A{at + 1}")

    def _by_title(self, row: Mapping[str, Input]) -> list[Input]:
        line: list[Input] = [None] * self.column_count
        for title, value in row.items():
            column = self._titled(title)
            if column < 0:
                raise KeyError(f"the table has no column titled {title!r}{self._near(str(title))}")
            line[column] = value
        return line

    # -- rows and columns ---------------------------------------------------------

    @property
    def rows(self) -> Lines:
        return Lines(self, 0)

    @property
    def columns(self) -> Lines:
        return Lines(self, 1)

    @property
    def row_count(self) -> int:
        return self._data.rows

    @property
    def column_count(self) -> int:
        return self._data.columns

    def resize(self, rows: int, columns: int) -> None:
        """Set the number of rows and columns. Lines are added or removed at the end."""
        if not (1 <= rows <= MAX_ROWS and 1 <= columns <= MAX_COLUMNS):
            raise ValueError(f"a table has 1 to {MAX_ROWS} rows and 1 to {MAX_COLUMNS} columns")
        for axis, (now, wanted) in enumerate(((self.row_count, rows), (self.column_count, columns))):
            if wanted > now:
                self._data.grow(axis, wanted)
            elif wanted < now:
                self._data.restructure(axis, list(range(wanted)))

    def _column(self, name: str | int) -> int:
        """Return the index of a column. Letters win; any other text is looked up in the header."""
        if isinstance(name, int):
            index = name
        elif not isinstance(name, str):
            raise TypeError(f"name a column by its letter, title or number, not {name!r}")
        else:
            index = column_index(name) if name.isalpha() and name.isascii() and len(name) < 4 else self.column_count
            if index >= self.column_count:
                index = self._titled(name)
        if not 0 <= index < self.column_count:
            raise IndexError(f"the table has no column {name!r}{self._near(str(name))}")
        return index

    def _near(self, title: str) -> str:
        titles = [v for row in range(self.header_rows) for v in self.rows[row].values if isinstance(v, str)]
        return hint(title, titles)

    def _titled(self, title: str) -> int:
        for row in range(self.header_rows):
            for column in range(self.column_count):
                if self._data.value(row, column) == title:
                    return column
        return -1

    def _set_region(self, field: str, count: int, limit: int, most: int = 5) -> None:
        if not 0 <= count <= most or count >= limit + 1:
            raise ValueError(f"a table has 0 to {most} header or footer lines, and fewer than its size")
        setattr(self._data.edit_model(), field, count)
        self._data.formulas_changed = True
        self._context.names.forget()

    @property
    def header_rows(self) -> int:
        return self._data.model.header_row_count

    @header_rows.setter
    def header_rows(self, count: int) -> None:
        self._set_region("header_row_count", count, self.row_count - self.footer_rows)

    @property
    def header_columns(self) -> int:
        return self._data.model.header_column_count

    @header_columns.setter
    def header_columns(self, count: int) -> None:
        self._set_region("header_column_count", count, self.column_count)

    @property
    def footer_rows(self) -> int:
        return self._data.model.footer_row_count

    @footer_rows.setter
    def footer_rows(self, count: int) -> None:
        self._set_region("footer_row_count", count, self.row_count - self.header_rows)

    @property
    def freeze_header_rows(self) -> bool:
        """Keep the header rows in view while scrolling."""
        return self._data.model.freeze_header_rows

    @freeze_header_rows.setter
    def freeze_header_rows(self, value: bool) -> None:
        self._data.edit_model().freeze_header_rows = value

    @property
    def freeze_header_columns(self) -> bool:
        return self._data.model.freeze_header_columns

    @freeze_header_columns.setter
    def freeze_header_columns(self, value: bool) -> None:
        self._data.edit_model().freeze_header_columns = value

    @property
    def repeat_header_rows(self) -> bool:
        """Print the header rows on each page."""
        return self._data.model.repeat_header_rows

    @repeat_header_rows.setter
    def repeat_header_rows(self, value: bool) -> None:
        self._data.edit_model().repeat_header_rows = value

    @property
    def repeat_header_columns(self) -> bool:
        return self._data.model.repeat_header_columns

    @repeat_header_columns.setter
    def repeat_header_columns(self, value: bool) -> None:
        self._data.edit_model().repeat_header_columns = value

    # -- name -------------------------------------------------------------------

    @property
    def name(self) -> str:
        return self._data.model.name

    @name.setter
    def name(self, name: str) -> None:
        if not name:
            raise ValueError("a table needs a name")
        if any(t.name == name and t != self for t in self.sheet.tables):
            raise ValueError(f"the sheet already has a table named {name!r}")
        self._data.edit_model().name = name
        self._context.names.forget()

    @property
    def name_visible(self) -> bool:
        return self._data.model.name_visible

    @name_visible.setter
    def name_visible(self, value: bool) -> None:
        self._data.edit_model().name_visible = value

    @property
    def title(self) -> str | None:
        """The table name if it is shown. Assign a text to rename and show it, None to hide it."""
        return self.name if self.name_visible else None

    @title.setter
    def title(self, value: Any) -> None:
        self.name_visible = value is not None
        if value is not None:
            self.name = str(value)

    # -- merge, sort, filter --------------------------------------------------------

    @property
    def merges(self) -> list[CellRange]:
        """Merged cells."""
        return [CellRange(self, area) for area in self._data.merges.values()]

    def sort(self, *columns: str | int, descending: bool | Sequence[bool] = False, rows: str | None = None) -> None:
        """Sort the body rows by one or more columns, first column first.

        Text sorts without case, blank cells go last. ``rows="2:9"`` sorts only those rows.
        """
        if not columns:
            raise ValueError("name at least one column to sort by")
        keys = [self._column(c) for c in columns]
        flags = [descending] * len(keys) if isinstance(descending, bool) else list(descending)
        if len(flags) != len(keys):
            raise ValueError("give one 'descending' for all columns, or one for each")
        body = self.body.area
        first, last = body.top, body.bottom
        if rows:
            part = parse_area(rows, self.row_count, self.column_count)
            first, last = max(part.top, first), min(part.bottom, last)
        for area in self._data.merges.values():
            if area.rows > 1 and area.top <= last and area.bottom >= first:
                raise ValueError(f"cannot sort across the merged cell {area.name}")
        order = list(range(first, last + 1))
        read = self._data.value
        for column, reverse in reversed(list(zip(keys, flags, strict=True))):
            order.sort(key=lambda row, c=column: _sort_key(read(row, c)), reverse=reverse)
            order.sort(key=lambda row, c=column: read(row, c) is None)
        self._data.restructure(0, [*range(first), *order, *range(last + 1, self.row_count)], follow=False)
        rules = self._data.edit_model().sort
        rules.Clear()
        rules.field_1 = 1 if rows else 0
        for column, reverse in zip(keys, flags, strict=True):
            rules.rules.add(column=column, descending=int(reverse))

    @property
    def sort_rules(self) -> list[tuple[str, bool]]:
        """Sort rules stored in the table, as (column letters, descending)."""
        return [(column_name(r.column), bool(r.descending)) for r in self._data.model.sort.rules]

    @property
    def is_pivot(self) -> bool:
        """Whether this is a pivot table."""
        return self._store[self._id].is_pivot

    @property
    def pivot(self) -> Pivot | None:
        """The settings and result of a pivot table, or None for an ordinary table."""
        return Pivot(self) if self.is_pivot else None

    @property
    def categories(self) -> Categories:
        """Rows in groups, with summaries: ``table.categories.group_by("Region")``."""
        return Categories(self)

    @property
    def filters(self) -> Filters:
        return Filters(self)

    def filter(self, column: str | int, *conditions: Condition) -> None:
        """Show only the rows that meet one of the conditions. Repeat it for more columns."""
        self.filters.add(column, *conditions)

    # -- place ----------------------------------------------------------------------

    @property
    def position(self) -> tuple[float, float]:
        """Left top corner. The app stores the right one if column A is there."""
        x, y = Drawable.position.fget(self)  # type: ignore[attr-defined]
        return (x - self.size[0] if self.right_to_left else x), y

    @position.setter
    def position(self, value: tuple[float, float]) -> None:
        x, y = value
        place = x + self.size[0] if self.right_to_left else x, y
        Drawable.position.fset(self, place)  # type: ignore[attr-defined]

    @property
    def size(self) -> tuple[float, float]:
        """Width of the shown columns and height of the shown rows. Text can make rows higher in the app."""
        width, height = (sum(line.size for line in lines if not line.hidden) for lines in (self.columns, self.rows))
        return round(width, 3), round(height, 3)

    @size.setter
    def size(self, value: tuple[float, float]) -> None:
        if min(value) <= 0:
            raise ValueError("a table needs some width and height")
        corner = self.position
        for lines, old, new in zip((self.columns, self.rows), self.size, value, strict=True):
            if old != new:
                for line in [line for line in lines if not line.hidden]:
                    line.size *= new / old
        self.position = corner

    def _lower_end(self) -> float:
        """How far down the table goes, with the rows that only the app shows: groups and totals."""
        extra = 0
        if self.pivot:
            extra = len(self.pivot.result) - self.row_count
        elif is_grouped(self._data):
            extra = sum(1 for _ in group_rows(self._data).walk())  # The root stands for the row of titles.
        return super()._lower_end() + extra * self._data.model.default_row_height

    # -- table style ----------------------------------------------------------------

    def _style(self) -> int:
        return self._data.model.style.id

    @contextmanager
    def _edit_style(self) -> Iterator[Any]:
        """Give the table's own style record to change, made from the shared one on first use."""
        store, styles = self._store, self._context.styles
        identifier = self._style()
        head = store[identifier].info
        if not head.is_child:
            identifier = styles.new_variation(identifier)
            self._data.edit_model().style.id = identifier
        record = store.edit(identifier)
        yield record.format
        record.changed_count = len(record.format.ListFields())  # Without it the app drops the style.

    def _style_value(self, field: str) -> Any:
        """Read a table style field through the parents."""
        identifier = self._style()
        while identifier in self._store:
            record = self._store[identifier]
            if record.format.HasField(field):
                return getattr(record.format, field)
            identifier = record.info.parent.id
        return None

    @property
    def alternating_rows(self) -> bool:
        return bool(self._style_value("alternating_rows"))

    @alternating_rows.setter
    def alternating_rows(self, value: bool) -> None:
        with self._edit_style() as style:
            style.alternating_rows = value

    @property
    def alternating_fill(self) -> Any:
        """Fill of every second row."""
        fill = self._style_value("alternating_fill")
        return None if fill is None else fill_from_record(fill, self._store)

    @alternating_fill.setter
    def alternating_fill(self, fill: FillLike) -> None:
        with self._edit_style() as style:
            style.alternating_fill.CopyFrom(fill_to_record(parse_fill(fill), self._store))
            style.alternating_rows = True

    @property
    def fit_rows_to_content(self) -> bool:
        """Make rows grow with their text."""
        return bool(self._style_value("fit_rows_to_content"))

    @fit_rows_to_content.setter
    def fit_rows_to_content(self, value: bool) -> None:
        with self._edit_style() as style:
            style.fit_rows_to_content = value

    @property
    def right_to_left(self) -> bool:
        """Column A is on the right, and text begins there."""
        return self._style_value("right_to_left") == 1

    @right_to_left.setter
    def right_to_left(self, value: bool) -> None:
        corner = self.position
        with self._edit_style() as style:
            style.right_to_left = int(value)
        self.position = corner

    def gridlines(self, **parts: bool | StrokeLike) -> None:
        """Show, hide or draw the lines between cells.

        Parts: ``horizontal``, ``vertical``, ``header_rows``, ``header_columns``, ``footer_rows``.

        >>> table.gridlines(horizontal=True, vertical=False, header_rows=Stroke("gray", 0.5))
        """
        for part, value in parts.items():
            if part not in _GRIDLINES:
                raise ValueError(f"no gridlines {part!r}; use one of {', '.join(_GRIDLINES)}")
            switch, strokes = _GRIDLINES[part]
            with self._edit_style() as style:
                setattr(style, switch, int(value is not False))
                if not isinstance(value, bool):
                    for name in strokes:
                        getattr(style, name).CopyFrom(Stroke.parse(value).to_record())

    @property
    def outline(self) -> bool:
        """Line around the whole table."""
        return bool(self._style_value("outline"))

    @outline.setter
    def outline(self, value: bool | StrokeLike) -> None:
        with self._edit_style() as style:
            style.outline = value is not False
            if not isinstance(value, bool):
                for name in ("outline_stroke", "outline_stroke_2"):
                    getattr(style, name).CopyFrom(Stroke.parse(value).to_record())

    @property
    def style_preset(self) -> int | None:
        """Number of the table style in the Format panel, from 0."""
        current = self._data.model.preset.id
        presets = self._context.table_presets
        return presets.index(current) if current in presets else None

    @style_preset.setter
    def style_preset(self, number: int) -> None:
        self._context.apply_table_preset(self._data.edit_model(), number)

    def _forget(self) -> None:
        self._context.unlink_forms(self._data.uid)
        self._context.engine.remove_table(self._data.uid)
        self._context.names.forget()

    def __repr__(self) -> str:
        return f"<Table {self.name!r}: {self.row_count} rows, {self.column_count} columns>"


def _lists(rows: Iterable[Sequence[Input]]) -> list[list[Input]]:
    """Check that rows are lists of values."""
    block = []
    for row in rows:
        if isinstance(row, (str, Mapping)) or not isinstance(row, Iterable):
            raise TypeError(f"a row is a list of values, not {row!r}")
        block.append(list(row))
    return block


def table_rows(rows: Iterable[Row]) -> list[list[Input]]:
    """Return the rows of a new table. The keys of dicts become its header."""
    rows = list(rows)
    if not rows or not all(isinstance(row, Mapping) for row in rows):
        return _lists(rows)  # type: ignore[arg-type]
    titles = list(dict.fromkeys(title for row in rows for title in row))
    return [titles, *([row.get(title) for title in titles] for row in rows)]  # type: ignore[union-attr, list-item]


def _sort_key(value: Value) -> tuple[int, Any]:
    """Order values as the app does: numbers, dates, durations, text, booleans."""
    if value is None:
        return 9, 0
    if isinstance(value, bool):
        return 4, value
    if isinstance(value, (int, float)):
        return 0, value
    if isinstance(value, str):
        return 3, value.casefold()
    kind = type(value).__name__
    return {"datetime": 1, "timedelta": 2}.get(kind, 8), str(value) if kind == "CellError" else value
