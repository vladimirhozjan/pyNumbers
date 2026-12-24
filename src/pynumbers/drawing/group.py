"""Groups of objects, and freehand drawings, which are groups of strokes."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING

from ..core.schema import new
from ..graphics import ColorLike, Stroke
from . import paths
from .base import Drawable, base_record
from .shapes import Shape, make_shape

if TYPE_CHECKING:
    from ..sheet import Sheet

Point = tuple[float, float]


class Group(Drawable):
    """Objects that move and resize as one. Their positions count from the corner of the group."""

    __slots__ = ()

    @property
    def objects(self) -> list[Drawable]:
        from .wrapping import wrap

        return [wrap(self.sheet, identifier) for identifier in self._order()]

    def _forget(self) -> None:
        for item in self.objects:
            item._forget()

    def _order(self) -> list[int]:
        return [r.id for r in self._record.children]

    def _set_order(self, order: Iterable[int]) -> None:
        record = self._edit()
        del record.children[:]
        for identifier in order:
            record.children.add(id=identifier)

    def ungroup(self) -> list[Drawable]:
        """Put the objects back on the sheet, in the place of the group."""
        left, top = self.position
        items, holder = self.objects, self.group or self.sheet
        for item in items:
            x, y = item.position
            item.position = left + x, top + y
            item._edit_drawable().parent.id = holder._id
        order = holder._order()
        at = order.index(self._id)
        order[at : at + 1] = [item._id for item in items]
        self._set_order([])
        holder._set_order(order)
        self._store.drop(self._id)
        return items


def make_group(sheet: Sheet, items: Sequence[Drawable]) -> int:
    from ..tables.table import Table

    if len(items) < 2:
        raise ValueError("a group needs two or more objects")
    if any(isinstance(item, Table) for item in items):
        raise ValueError("Numbers cannot group tables")
    if any(item.sheet != sheet or item.group for item in items):
        raise ValueError("the objects of a group must lie directly on this sheet")
    left = min(item.position[0] for item in items)
    top = min(item.position[1] for item in items)
    right = max(item.position[0] + item.size[0] for item in items)
    bottom = max(item.position[1] + item.size[1] for item in items)
    record = new("Group", placement=base_record((left, top), (right - left, bottom - top)))
    record.placement.parent.id = sheet._id
    record.placement.keep_proportions = True
    order = sheet._order()
    chosen = {item._id for item in items}
    for identifier in order:
        if identifier in chosen:
            record.children.add(id=identifier)
    group = sheet._store.add(record, near=sheet._id).id
    for item in items:
        x, y = item.position
        item.position = x - left, y - top
        item._edit_drawable().parent.id = group
    # The group takes the place of its topmost object.
    top_most = max(order.index(identifier) for identifier in chosen)
    order[top_most] = group
    sheet._set_order(i for i in order if i not in chosen)
    return group


class Drawing(Group):
    """A freehand drawing."""

    __slots__ = ()

    @property
    def strokes(self) -> list[Shape]:
        return [item for item in self.objects if isinstance(item, Shape)]

    @property
    def opacity(self) -> float:
        return self._record.drawing.opacity


def make_drawing(sheet: Sheet, strokes: Sequence[Sequence[Point]], color: ColorLike, width: float) -> int:
    if not strokes or any(len(points) < 2 for points in strokes):
        raise ValueError("a drawing needs strokes of two or more points")
    every = [point for points in strokes for point in points]
    left, top = min(p[0] for p in every), min(p[1] for p in every)
    size = max(p[0] for p in every) - left, max(p[1] for p in every) - top
    record = new("Group", placement=base_record((left, top), size))
    record.placement.parent.id = sheet._id
    record.placement.keep_proportions = True
    record.drawing.opacity = 1.0
    drawing = sheet._store.add(record, near=sheet._id).id
    children = []
    for points in strokes:
        x, y = min(p[0] for p in points), min(p[1] for p in points)
        box = max(p[0] for p in points) - x, max(p[1] for p in points) - y
        local = [(p[0] - x, p[1] - y) for p in points]
        outline = paths.bezier([("M", local[:1]), *(("L", [p]) for p in local[1:])], *box)
        child = make_shape(sheet, outline, (x - left, y - top), box, style="drawingline-0-drawinglineStyle")
        Shape(sheet, child).set_style(stroke=Stroke(color, width))
        sheet._store.edit(child).shape.placement.parent.id = drawing
        children.append(child)
    Drawing(sheet, drawing)._set_order(children)
    return drawing
