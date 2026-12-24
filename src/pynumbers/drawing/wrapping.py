"""Finds the Python class for an object that lies on a sheet."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..charts.chart import Chart
from ..tables.table import Table
from .base import Drawable
from .group import Drawing, Group
from .media import (
    Equation,
    Gallery,
    Image,
    Model3D,
    Movie,
    Sound,
    WebVideo,
)
from .shapes import ConnectionLine, Line, Shape

if TYPE_CHECKING:
    from ..sheet import Sheet


def wrap(sheet: Sheet, identifier: int) -> Drawable:
    """Return the Python object for a stored one."""
    record = sheet._store[identifier]
    return _class_of(record)(sheet, identifier)


def _class_of(record: Any) -> type[Drawable]:
    kind = record.DESCRIPTOR.name
    if kind == "Shape":
        return Line if _is_line(record) else Shape
    if kind == "Image":
        if record.HasField("web_video"):
            return WebVideo
        if record.HasField("gallery"):
            return Gallery
        return Equation if record.HasField("equation") else Image
    if kind == "Movie":
        return Model3D if record.HasField("model") else Sound if record.is_sound else Movie
    if kind == "Group":
        return Drawing if record.HasField("drawing") else Group
    return {
        "TableObject": Table,
        "ChartObject": Chart,
        "Connector": ConnectionLine,
    }.get(kind, Drawable)


def _is_line(record: Any) -> bool:
    """An open path of two points is a line, as in the app."""
    source = record.shape.path
    if record.is_text_box or not source.HasField("path_shape"):
        return False
    return [e.kind for e in source.path_shape.path.steps] == [1, 2]
