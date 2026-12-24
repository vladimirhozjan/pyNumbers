"""Sheet: a canvas with tables, charts and other objects, and its page setup."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from . import objects
from .charts.chart import Chart
from .context import FORM, Context
from .copying import copy_object, free_name
from .core.schema import new
from .drawing.base import Drawable
from .drawing.wrapping import wrap
from .graphics import Color, ColorLike, Fill, FillLike, fill_from_record, fill_to_record, parse_fill
from .page import PageSetup
from .tables.table import Table

if TYPE_CHECKING:
    from .document import Document

_GAP = 30.0


class Sheet:
    """A sheet of a document.

    >>> sheet = doc.sheets[0]
    >>> table = sheet.tables.add("Costs", [["Item", "Price"], ["Paper", 12.5]])
    """

    __slots__ = ("_context", "_id", "_store", "document")

    def __init__(self, document: Document, identifier: int) -> None:
        self.document = document
        self._context: Context = document._context
        self._store = self._context.store
        self._id = identifier

    @property
    def _record(self) -> Any:
        return self._context.sheet_record(self._id)

    def _edit(self) -> Any:
        record = self._store.edit(self._id)
        return record.sheet if record.DESCRIPTOR.name == FORM else record

    @property
    def name(self) -> str:
        return self._record.name

    @name.setter
    def name(self, name: str) -> None:
        if not name:
            raise ValueError("a sheet needs a name")
        if any(s.name == name and s._id != self._id for s in self.document.sheets):
            raise ValueError(f"the document already has a sheet named {name!r}")
        self._edit().name = name
        self._context.names.forget()

    @property
    def hidden(self) -> bool:
        return self._record.hidden

    @hidden.setter
    def hidden(self, value: bool) -> None:
        if value and all(s.hidden or s._id == self._id for s in self.document.sheets):
            raise ValueError("a document needs at least one visible sheet")
        self._edit().hidden = value

    @property
    def page(self) -> PageSetup:
        """Paper orientation, margins, headers and footers for print and PDF."""
        return PageSetup(self)

    # -- look -------------------------------------------------------------------

    def _look(self, field: str) -> Any:
        identifier = self._record.style.id
        while identifier in self._store:
            record = self._store[identifier]
            if record.format.HasField(field):
                fill = fill_from_record(getattr(record.format, field), self._store)
                return fill
            identifier = record.info.parent.id
        return None

    def _set_look(self, field: str, fill: Any) -> None:
        identifier = self._record.style.id
        if not self._store[identifier].info.is_child:
            identifier = self._context.styles.new_variation(identifier)
            self._edit().style.id = identifier
        style = self._store.edit(identifier)
        getattr(style.format, field).CopyFrom(fill_to_record(fill, self._store))
        style.changed_count = len(style.format.ListFields())  # Without it the app drops the style.

    @property
    def vertical_guides(self) -> list[float]:
        """Alignment guides: their distances from the left edge of the sheet, in points."""
        return self._guides(1)

    @vertical_guides.setter
    def vertical_guides(self, places: Iterable[float]) -> None:
        self._set_guides(1, places)

    @property
    def horizontal_guides(self) -> list[float]:
        """Alignment guides: their distances from the top edge of the sheet, in points."""
        return self._guides(0)

    @horizontal_guides.setter
    def horizontal_guides(self, places: Iterable[float]) -> None:
        self._set_guides(0, places)

    def _guides(self, kind: int) -> list[float]:
        storage = self._record.guides.id
        guides = self._store[storage].guides if storage in self._store else ()
        return [guide.position for guide in guides if guide.vertical == kind]

    def _set_guides(self, kind: int, places: Iterable[float]) -> None:
        reference = self._edit().guides
        if reference.id not in self._store:
            reference.CopyFrom(self._store.add(new("Guides"), near=self._id))
        record = self._store.edit(reference)
        others = [(guide.vertical, guide.position) for guide in record.guides if guide.vertical != kind]
        del record.guides[:]
        for found, position in [*others, *((kind, place) for place in places)]:
            record.guides.add(vertical=found, position=position)

    @property
    def background(self) -> Fill | None:
        return self._look("background")

    @background.setter
    def background(self, fill: FillLike) -> None:
        self._set_look("background", parse_fill(fill))

    @property
    def tab_color(self) -> Color | None:
        color = self._look("tab_color")
        return color if isinstance(color, Color) else None

    @tab_color.setter
    def tab_color(self, color: ColorLike | None) -> None:
        self._set_look("tab_color", parse_fill("none" if color is None else color))

    # -- objects ----------------------------------------------------------------

    @property
    def objects(self) -> list[Drawable]:
        """Every object on the sheet, from back to front."""
        return [wrap(self, identifier) for identifier in self._order() if identifier in self._store]

    @property
    def tables(self) -> objects.Tables:
        return objects.Tables(self)

    @property
    def charts(self) -> objects.Charts:
        return objects.Charts(self)

    @property
    def shapes(self) -> objects.Shapes:
        return objects.Shapes(self)

    @property
    def text_boxes(self) -> objects.TextBoxes:
        return objects.TextBoxes(self)

    @property
    def lines(self) -> objects.Lines:
        return objects.Lines(self)

    @property
    def images(self) -> objects.Images:
        return objects.Images(self)

    @property
    def galleries(self) -> objects.Galleries:
        return objects.Galleries(self)

    @property
    def movies(self) -> objects.Movies:
        return objects.Movies(self)

    @property
    def sounds(self) -> objects.Sounds:
        return objects.Sounds(self)

    @property
    def web_videos(self) -> objects.WebVideos:
        return objects.WebVideos(self)

    @property
    def models(self) -> objects.Models:
        return objects.Models(self)

    @property
    def equations(self) -> objects.Equations:
        return objects.Equations(self)

    @property
    def drawings(self) -> objects.Drawings:
        return objects.Drawings(self)

    @property
    def groups(self) -> objects.Groups:
        return objects.Groups(self)

    def _order(self) -> list[int]:
        return [reference.id for reference in self._record.objects]

    def _set_order(self, order: Iterable[int]) -> None:
        record = self._edit()
        del record.objects[:]
        for identifier in order:
            record.objects.add(id=identifier)

    def _bottom(self) -> float:
        """Return a free place below all objects."""
        ends = [item._lower_end() for item in self.objects]
        return max(ends) + _GAP if ends else 0.0

    def _adopt(self, identifier: int, *, outline: bool = False) -> None:
        """Put a new object on top of the sheet. ``outline`` lists it in the sidebar."""
        self._edit().objects.add(id=identifier)
        if outline:
            self.document._outline_add(self._id, identifier)
        self._context.names.forget()

    def _copy(self, item: Drawable) -> Any:
        """Put a copy of an object, of this or another sheet, on top."""
        identifier = copy_object(self._context, item._id)[item._id]
        made = wrap(self, identifier)
        made._edit_drawable().parent.id = self._id
        is_table = isinstance(made, Table)
        if is_table and made.name in self.tables:
            made.name = free_name(made.name, self.tables)
        self._adopt(identifier, outline=is_table or isinstance(made, Chart))
        if is_table and made.pivot:
            made.pivot.refresh()
        return made

    def _remove(self, item: Drawable) -> None:
        holder = item.group or self
        holder._set_order([i for i in holder._order() if i != item._id])
        item._forget()
        self.document._outline_remove(item._id)
        self._store.drop(item._id)

    def duplicate(self, name: str | None = None) -> Sheet:
        """Copy the sheet with everything on it. The copy stands right after it."""
        return self.document.sheets.duplicate(self, name)

    def delete(self) -> None:
        self.document.sheets.remove(self)

    def __repr__(self) -> str:
        return f"<Sheet {self.name!r}>"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Sheet) and other._store is self._store and other._id == self._id

    def __hash__(self) -> int:
        return hash(self._id)
