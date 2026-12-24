"""Cell borders: runs of line along each row and column edge."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..core.schema import new
from ..errors import UnsupportedError
from ..graphics import Stroke

if TYPE_CHECKING:
    from ..context import Context

SIDES = ("top", "right", "bottom", "left")
_LISTS = {
    "left": "left",
    "right": "right",
    "top": "top",
    "bottom": "bottom",
}
# The same edge as seen from the cell on its other side: (side, row step, column step).
_FACING = {
    "top": ("bottom", -1, 0),
    "bottom": ("top", 1, 0),
    "left": ("right", 0, -1),
    "right": ("left", 0, 1),
}


class Borders:
    """The border lines of one table, kept in a record of its own.

    A table with categories has None for it: the app would draw the lines on other cells.
    """

    def __init__(self, context: Context, home: int | None) -> None:
        self._store = context.store
        self._home = home
        self._latest: Any = None
        self._layers: dict[tuple[str, int], int] = {}
        for side, name in _LISTS.items() if home is not None else ():
            for reference in getattr(self._store[home], name):
                self._layers[side, self._store[reference].index] = reference.id

    def get(self, row: int, column: int, side: str) -> Stroke | None:
        """Return the line drawn on one side of a cell, or None if only the table style applies."""
        facing, row_step, column_step = _FACING[side]
        found = [
            run
            for run in (
                self._run(side, row, column),
                self._run(facing, row + row_step, column + column_step),
            )
            if run is not None
        ]
        return Stroke.from_record(max(found, key=lambda run: run.order).stroke) if found else None

    def _run(self, side: str, row: int, column: int) -> Any:
        line, at = (row, column) if side in ("top", "bottom") else (column, row)
        layer = self._layers.get((side, line))
        if layer is not None:
            for run in self._store[layer].borders:
                if run.start <= at < run.start + run.length:
                    return run
        return None

    def set(self, side: str, line: int, first: int, count: int, stroke: Stroke) -> None:
        """Draw along one side of a row (top, bottom) or column (left, right)."""
        if self._home is None:
            raise UnsupportedError(
                "a table with categories keeps no borders of its own: Numbers cuts them off. "
                "Use the borders of table.style"
            )
        home = self._store.edit(self._home)
        facing, row_step, column_step = _FACING[side]
        record = stroke.to_record()
        if record != self._latest:  # The same line drawn on cell after cell becomes one run.
            home.change_count += 1
            self._latest = record
        limit = home.row_count if side in ("top", "bottom") else home.column_count
        for edge, index in ((side, line), (facing, line + row_step + column_step)):
            if 0 <= index < limit:
                self._draw(edge, index, first, count, record, home.change_count)

    def _draw(self, side: str, line: int, first: int, count: int, stroke: Any, order: int) -> None:
        identifier = self._layers.get((side, line))
        if identifier is None:
            reference = self._store.add(new("LineBorders", index=line), near=self._home)
            getattr(self._store.edit(self._home), _LISTS[side]).add().CopyFrom(reference)
            identifier = self._layers[side, line] = reference.id
        layer = self._store.edit(identifier)
        end = first + count
        runs: list[Any] = []
        for run in layer.borders:
            run_end = run.start + run.length
            for begin, stop in ((run.start, min(run_end, first)), (max(run.start, end), run_end)):
                if begin < stop:
                    piece = type(run)()
                    piece.CopyFrom(run)
                    piece.start, piece.length = begin, stop - begin
                    runs.append(piece)
        runs.append(
            new(
                "Border",
                start=first,
                length=count,
                stroke=stroke,
                order=order,
            )
        )
        runs.sort(key=lambda run: run.start)
        joined = runs[:1]
        for run in runs[1:]:
            last = joined[-1]
            if last.order == run.order and last.start + last.length == run.start and last.stroke == run.stroke:
                last.length += run.length
            else:
                joined.append(run)
        del layer.borders[:]
        layer.borders.extend(joined)

    def drop(self) -> None:
        """Forget all lines."""
        if self._home is not None:
            self._store.drop(*self._layers.values(), self._home)
        self._layers, self._home = {}, None

    def resize(self, rows: int, columns: int) -> None:
        if self._home is None:
            return
        home = self._store.edit(self._home)
        home.row_count, home.column_count = rows, columns

    def remap(self, axis: int, move: Any) -> None:
        """Follow inserted, removed or moved rows (axis 0) or columns (axis 1)."""
        if self._home is None:
            return
        across = ("top", "bottom") if axis == 0 else ("left", "right")
        layers: dict[tuple[str, int], int] = {}
        dropped = []
        for (side, line), identifier in self._layers.items():
            layer = self._store.edit(identifier)
            if side in across:
                target = move(line)
                if target is None:
                    dropped.append(identifier)
                    continue
                layer.index = line = target
            else:
                cells = {move(at): run for run in layer.borders for at in range(run.start, run.start + run.length)}
                cells.pop(None, None)
                runs = _join(cells)
                del layer.borders[:]
                layer.borders.extend(runs)
            layers[side, line] = identifier
        self._layers = layers
        home = self._store.edit(self._home)
        for side, name in _LISTS.items():
            field = getattr(home, name)
            del field[:]
            for (owner, _), identifier in sorted(layers.items()):
                if owner == side:
                    field.add(id=identifier)
        self._store.drop(*dropped)


def _join(cells: dict[int, Any]) -> list[Any]:
    runs: list[Any] = []
    source = None
    for at in sorted(cells):
        if runs and source is cells[at] and runs[-1].start + runs[-1].length == at:
            runs[-1].length += 1
            continue
        source = cells[at]
        run = type(source)()
        run.CopyFrom(source)
        run.start, run.length = at, 1
        runs.append(run)
    return runs
