"""Cells of one table, by row.

Cells stay packed until something needs their fields. A cell that nobody changes
is written back as the bytes that were read.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Iterator
from typing import Any

from ..core.store import ObjectStore, new
from .cellcodec import CellData

# Older versions of the app read these fields. Numbers itself writes stubs there.
_LEGACY_CELL = b"\x04" + bytes(11)
_OFFSETS = 255
_MAX_NARROW_OFFSET = 0x7FFF
TILE_ROWS = 256

Row = dict[int, "bytes | CellData"]


class Grid:
    def __init__(self, store: ObjectStore, data_store: Any) -> None:
        self._store = store
        self._tile_ids = [(t.index, t.object.id) for t in data_store.blocks.blocks]
        self._tile_rows = data_store.blocks.rows_per_block or TILE_ROWS
        self.rows: dict[int, Row] = {}
        self._dirty: set[int] = set()
        self._moved = False
        for tile_id, identifier in self._tile_ids:
            self._load(store[identifier], tile_id * self._tile_rows)

    def _load(self, tile: Any, first_row: int) -> None:
        for info in tile.rows:
            buffer, raw_offsets = info.cells, info.offsets
            offsets = struct.unpack(f"<{len(raw_offsets) // 2}h", raw_offsets)
            scale = 4 if info.wide_offsets else 1
            starts = [(column, at * scale) for column, at in enumerate(offsets) if at >= 0]
            ends = [at for _, at in starts[1:]]
            ends.append(len(buffer))
            self.rows[first_row + info.row] = {
                column: buffer[at:end] for (column, at), end in zip(starts, ends, strict=True)
            }

    def get(self, row: int, column: int) -> bytes | CellData | None:
        cells = self.rows.get(row)
        return cells.get(column) if cells else None

    def read(self, row: int, column: int) -> CellData | None:
        """Return the decoded cell for reading."""
        cells = self.rows.get(row)
        cell = cells.get(column) if cells else None
        if type(cell) is bytes:
            cell = cells[column] = CellData.unpack(cell)  # type: ignore[index]
        return cell  # type: ignore[return-value]

    def edit(self, row: int, column: int) -> CellData:
        """Return the decoded cell for writing, and create it if needed."""
        cell = self.read(row, column)
        if cell is None:
            cell = self.rows.setdefault(row, {})[column] = CellData()
        self._dirty.add(row // self._tile_rows)
        return cell

    def put(self, row: int, column: int, cell: bytes | CellData | None) -> None:
        if cell is None:
            cells = self.rows.get(row)
            if cells is None or cells.pop(column, None) is None:
                return
        else:
            self.rows.setdefault(row, {})[column] = cell
        self._dirty.add(row // self._tile_rows)

    def touch(self, row: int) -> None:
        """Note that the cells of a row changed."""
        self._dirty.add(row // self._tile_rows)

    @property
    def is_changed(self) -> bool:
        return self._moved or bool(self._dirty)

    def __iter__(self) -> Iterator[tuple[int, int]]:
        for row, cells in self.rows.items():
            for column in cells:
                yield row, column

    def remap(self, axis: int, move: Callable[[int], int | None]) -> None:
        """Renumber rows (axis 0) or columns (axis 1). ``move`` returns None for a removed line."""
        self._moved = True
        if axis == 0:
            moved = ((move(row), cells) for row, cells in self.rows.items())
            self.rows = {row: cells for row, cells in moved if row is not None}
        else:
            for row, cells in self.rows.items():
                shifted = ((move(column), cell) for column, cell in cells.items())
                self.rows[row] = {column: cell for column, cell in shifted if column is not None}

    # -- write ----------------------------------------------------------------

    def flush(self, data_store: Any) -> bool:
        """Write changed tiles. ``data_store`` is the record to update. Return True if any changed."""
        if not self._dirty and not self._moved:
            return False
        tiles: dict[int, list[int]] = {}
        for row in sorted(self.rows):
            if self.rows[row]:
                tiles.setdefault(row // self._tile_rows, []).append(row)
        existing = dict(self._tile_ids)
        if 0 in existing:
            tiles.setdefault(0, [])
        for tile_id, rows in tiles.items():
            if not (self._moved or tile_id in self._dirty):
                continue
            tile = self._encode_tile(rows)
            if tile_id in existing:
                target = self._store.edit(existing[tile_id])
                target.CopyFrom(tile)
            else:
                existing[tile_id] = self._store.add(tile, component="Tables/Tile").id
        removed = [identifier for tile_id, identifier in existing.items() if tile_id not in tiles]
        existing = {t: i for t, i in existing.items() if t in tiles}
        self._tile_ids = sorted(existing.items())
        del data_store.blocks.blocks[:]
        for tile_id, identifier in self._tile_ids:
            data_store.blocks.blocks.add(index=tile_id, object={"id": identifier})
        data_store.blocks.uses_wide_offsets = data_store.blocks.uses_wide_offsets or any(
            self._store[i].uses_wide_offsets for _, i in self._tile_ids
        )
        data_store.block_count = max(data_store.block_count, max(existing, default=0) + 1)
        del data_store.block_starts.starts[:]
        for tile_id, _ in self._tile_ids:
            data_store.block_starts.starts.add(first_row=tile_id * self._tile_rows, block_index=tile_id)
        self._store.drop(*removed)
        self._dirty.clear()
        self._moved = False
        return True

    def _encode_tile(self, rows: list[int]) -> Any:
        tile = new("CellBlock", field_1=0, field_2=0, field_3=0, row_count=0)
        tile.version = 5
        tile.field_7 = 1
        for row in rows:
            cells = self.rows[row]
            offsets, legacy = [-1] * _OFFSETS, [-1] * _OFFSETS
            parts, at = [], 0
            columns = sorted(cells)
            if columns[-1] >= _OFFSETS:
                offsets += [-1] * (columns[-1] + 1 - _OFFSETS)
                legacy += [-1] * (columns[-1] + 1 - _OFFSETS)
            for count, column in enumerate(columns):
                cell = cells[column]
                raw = cell if type(cell) is bytes else cell.pack()
                offsets[column] = at
                legacy[column] = count * len(_LEGACY_CELL)
                parts.append(raw)
                at += len(raw)
            wide = at > _MAX_NARROW_OFFSET
            if wide:
                offsets = [o if o < 0 else o // 4 for o in offsets]
                tile.uses_wide_offsets = True
            layout = struct.Struct(f"<{len(offsets)}h")
            tile.rows.add(
                row=row % self._tile_rows,
                cell_count=len(columns),
                old_cells=_LEGACY_CELL * len(columns),
                old_offsets=layout.pack(*legacy),
                version=5,
                cells=b"".join(parts),
                offsets=layout.pack(*offsets),
                wide_offsets=wide,
            )
            tile.row_count += 1
        return tile
