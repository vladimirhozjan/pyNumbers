"""Cells and blocks of cells: the part of the table API that people use most."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import TYPE_CHECKING, Any

from ..comments import Comment
from ..coordinates import Area, cell_name
from ..core.locales import speaking
from ..display import show
from ..errors import UnsupportedError
from ..formats import Format
from ..graphics import Stroke, StrokeLike
from ..styles import CELL_STYLE, TEXT_STYLE, Style, handled
from ..text import RichText
from ..values import CellError
from .borders import SIDES
from .data import Input, TableData, Value
from .highlighting import Rule, read_rules, write_rules

if TYPE_CHECKING:
    from .table import Table

# The app has no lines around the paragraphs of a cell, and one direction for the whole table.
_CELL_PARTS, _TEXT_PARTS = handled(CELL_STYLE), handled(TEXT_STYLE) - {"rule", "rule_position", "direction"}


class CellRange:
    """A block of cells. Changes apply to every cell in it.

    >>> table["B2:D9"].set_style(bold=True, fill="lightyellow")
    >>> table["B2:B9"].format = Currency("EUR")
    """

    __slots__ = ("area", "table")

    def __init__(self, table: Table, area: Area) -> None:
        self.table = table
        self.area = area

    @property
    def _data(self) -> TableData:
        return self.table._data

    @property
    def name(self) -> str:
        """Address, such as ``B2:D9``."""
        return self.area.name

    def _positions(self) -> Iterator[tuple[int, int]]:
        top, left, bottom, right = self.area
        for row in range(top, bottom + 1):
            for column in range(left, right + 1):
                yield row, column

    def __iter__(self) -> Iterator[Cell]:
        """Go through the cells row by row."""
        for row, column in self._positions():
            yield Cell(self.table, row, column)

    def __getitem__(self, number: int) -> Cell:
        """The cell with a number, counted from 0 row by row."""
        count = len(self)
        if not -count <= number < count:
            raise IndexError(f"{self.name} has {count} cells")
        down, across = divmod(number % count, self.area.columns)
        return Cell(self.table, self.area.top + down, self.area.left + across)

    def __len__(self) -> int:
        return self.area.rows * self.area.columns

    # -- content ----------------------------------------------------------------

    @property
    def values(self) -> list[list[Value]]:
        """Values as a list of rows. Assign a list of rows, or one value for all cells."""
        read = self._data.value
        top, left, bottom, right = self.area
        return [[read(r, c) for c in range(left, right + 1)] for r in range(top, bottom + 1)]

    @values.setter
    def values(self, rows: Sequence[Sequence[Input]] | Input) -> None:
        if not isinstance(rows, (list, tuple)):
            rows = [[rows] * self.area.columns] * self.area.rows
        if len(rows) != self.area.rows or any(len(row) != self.area.columns for row in rows):
            raise ValueError(f"{self.name} needs {self.area.rows} rows of {self.area.columns} values")
        self._data.write_rows(self.area.top, self.area.left, rows)

    def clear(self) -> None:
        """Empty the cells: values, formats, styles and comments."""
        for row, column in self._positions():
            self._data.clear(row, column)

    def clear_values(self) -> None:
        """Remove the values, keep the looks."""
        for row, column in self._positions():
            self._data.set_value(row, column, None)

    # -- looks ------------------------------------------------------------------

    def set_format(self, value: Format | None) -> None:
        for row, column in self._positions():
            self._data.set_format(row, column, value)

    format = property(None, set_format, doc="Data format or control, such as ``Percentage(1)`` or ``Checkbox()``.")

    def set_style(self, named: str | None = None, **parts: Any) -> None:
        """Change the given parts of the style and keep the others.

        ``named`` applies a text style of the document first. See :class:`Style` for the parts.
        """
        style = Style.of(parts)
        values = dict(style.items())
        unknown = values.keys() - _CELL_PARTS - _TEXT_PARTS
        if unknown:
            names = ", ".join(sorted(unknown))
            raise ValueError(f"cells have no {names}; see .set_border() for lines, table.right_to_left for direction")
        data, sheet = self._data, self._data.context.styles
        base = sheet.named(TEXT_STYLE, named) if named else None
        made: dict[tuple[int, str], int] = {}
        for field, handles in (("cell_style", _CELL_PARTS), ("text_style", _TEXT_PARTS)):
            wanted = {n: v for n, v in values.items() if n in handles}
            start = base if field == "text_style" else None
            if not wanted and start is None:
                continue
            for row, column in self._positions():
                current = start or data.style_id(row, column, field)
                key = current, field
                if key not in made:
                    made[key] = sheet.variation(current, wanted)
                data.set_style_id(row, column, field, made[key])

    def _replace_style(self, style: Style | None) -> None:
        for row, column in self._positions():
            for field in ("cell_style", "text_style"):
                self._data.set_style_id(row, column, field, None)
        if style is not None:
            self.set_style(**dict(style.items()))

    style = property(None, _replace_style, doc="Replace the whole style; None goes back to the table style.")

    def set_border(
        self,
        line: StrokeLike | None = None,
        *,
        top: StrokeLike | None = None,
        right: StrokeLike | None = None,
        bottom: StrokeLike | None = None,
        left: StrokeLike | None = None,
        inside: StrokeLike | None = None,
    ) -> None:
        """Draw lines. ``line`` goes around the block, ``inside`` between its cells.

        ``"none"`` hides a line that the table style draws.
        """
        if self._data.store[self._data.info].is_pivot:
            raise UnsupportedError(
                "a pivot table keeps no borders of its own: Numbers removes them. Use the borders of table.style"
            )
        area, borders = self.area, self._data.borders
        edges = {
            "top": (top, area.top, area.left, area.columns),
            "bottom": (bottom, area.bottom, area.left, area.columns),
            "left": (left, area.left, area.top, area.rows),
            "right": (right, area.right, area.top, area.rows),
        }
        for side, (own, index, first, count) in edges.items():
            stroke = own if own is not None else line
            if stroke is not None:
                borders.set(side, index, first, count, Stroke.parse(stroke))
        if inside is not None:
            stroke = Stroke.parse(inside)
            for row in range(area.top, area.bottom):
                borders.set("bottom", row, area.left, area.columns, stroke)
            for column in range(area.left, area.right):
                borders.set("right", column, area.top, area.rows, stroke)

    # -- highlighting -------------------------------------------------------------

    def highlight(self, *rules: Rule) -> None:
        """Set the conditional highlighting rules; the first one that matches wins. None removes them.

        A cell in a rule goes with the first cell of the block; the others look at the cell
        that lies equally far from them.

        >>> table["C2:C9"].highlight(Rule(when.greater_than(100), fill="salmon"))
        """
        data = self._data
        made = write_rules(data, rules, (self.area.top, self.area.left)) if rules else None
        for row, column in self._positions():
            data.set_highlighting(row, column, made)
        data.highlighting_changed = True

    # -- merge ------------------------------------------------------------------

    def merge(self) -> None:
        """Make one cell of the block. The top left value stays."""
        data = self._data
        if len(self) < 2:
            raise ValueError("a merge needs two or more cells")
        for area in data.merges.values():
            if area.intersects(self.area):
                raise ValueError(f"{self.name} touches the merged cell {area.name}")
        for row, column in self._positions():
            if (row, column) != self.area[:2]:
                data.set_value(row, column, None)
        data.merges[max(data.merges, default=-1) + 1] = self.area
        data.write_merges()

    def unmerge(self) -> None:
        """Split every merged cell that touches this block."""
        data = self._data
        kept = {i: area for i, area in data.merges.items() if not area.intersects(self.area)}
        if len(kept) != len(data.merges):
            data.merges = kept
            data.write_merges()

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.name} of {self.table.name!r}>"


class Cell(CellRange):
    """One cell.

    >>> table["B4"].value = 12.5
    >>> table["B5"].formula = "=SUM(B2:B4)"
    """

    __slots__ = ()

    def __init__(self, table: Table, row: int, column: int) -> None:
        super().__init__(table, Area(row, column, row, column))

    @property
    def row(self) -> int:
        """Row number, from 0."""
        return self.area.top

    @property
    def column(self) -> int:
        """Column number, from 0."""
        return self.area.left

    @property
    def name(self) -> str:
        return cell_name(self.row, self.column)

    @property
    def value(self) -> Value:
        """The value: number, text, bool, datetime, timedelta, CellError or None.

        A text that starts with ``=`` is stored as a formula. A formula cell gives the result
        that Numbers last calculated, and None when Numbers has not calculated it yet.
        """
        return self._data.value(self.row, self.column)

    @value.setter
    def value(self, value: Input) -> None:
        self._data.set_value(self.row, self.column, value)

    @property
    def formula(self) -> str | None:
        """The formula as text, such as ``=SUM(B2:B4)``, or None."""
        return self._data.formula(self.row, self.column)

    @formula.setter
    def formula(self, text: str | None) -> None:
        self.value = None if text is None else "=" + text.removeprefix("=")

    @property
    def text(self) -> str:
        """The value as the app shows it, with its format: ``€1,234.50``, ``12%``, ``3/14/25``."""
        value = self.value
        if isinstance(value, CellError):
            return ""
        with speaking(self._data.context.locale):
            return show(value, self._data.shown_format(self.row, self.column))

    @property
    def spilled_from(self) -> Cell | None:
        """The cell whose formula fills this one, when a formula gives more than one value."""
        owner = self._data.spilled_from(self.row, self.column)
        return None if owner is None else Cell(self.table, *owner)

    @property
    def rich_text(self) -> RichText:
        """The text with its styles and links. Assign it to ``value`` to change the cell."""
        return self._data.rich_text(self.row, self.column)

    @property
    def format(self) -> Format | None:
        """Data format or control, such as ``Percentage(1)`` or ``Checkbox()``."""
        return self._data.format(self.row, self.column)

    @format.setter
    def format(self, value: Format | None) -> None:
        self.set_format(value)

    @property
    def style(self) -> Style:
        """The look of the cell, with what the table style gives. Assign a Style to replace it."""
        data = self._data
        sheet = data.context.styles
        text = sheet.values(data.style_id(self.row, self.column, "text_style"))
        return Style(**text | sheet.values(data.style_id(self.row, self.column, "cell_style")))

    @style.setter
    def style(self, value: Style | str | None) -> None:
        if isinstance(value, str):
            self._replace_style(None)
            self.set_style(value)
        else:
            self._replace_style(value)

    @property
    def style_name(self) -> str | None:
        """Name of the text style that the cell is based on."""
        return self._data.context.styles.name_of(self._data.style_id(self.row, self.column, "text_style"))

    @property
    def borders(self) -> dict[str, Stroke | None]:
        """Lines by side: top, right, bottom, left. None where only the table style draws."""
        return {side: self._data.borders.get(self.row, self.column, side) for side in SIDES}

    @property
    def rules(self) -> list[Rule]:
        """Conditional highlighting rules of the cell."""
        found = self._data.highlighting(self.row, self.column)
        return read_rules(self.table, found, self.row, self.column) if found else []

    @property
    def comment(self) -> Comment | None:
        found = self._data.comment(self.row, self.column)
        if not found:
            return None
        return self._data.context.comments.read(found).stored_by(
            lambda comment: self._data.set_comment(self.row, self.column, comment)
        )

    @comment.setter
    def comment(self, value: Comment | str | None) -> None:
        self._data.set_comment(self.row, self.column, value)

    @property
    def merged_area(self) -> CellRange | None:
        """The merged block that this cell is part of."""
        for area in self._data.merges.values():
            if area.contains(self.row, self.column):
                return CellRange(self.table, area)
        return None
