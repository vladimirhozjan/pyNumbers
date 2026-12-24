"""What every object on a sheet has: place, size, order, title, caption, comment and link."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Self

from ..comments import Comment
from ..core.schema import new
from ..text import RichText
from .paths import rectangle

if TYPE_CHECKING:
    from ..sheet import Sheet
    from .group import Group

# How far from the original the app puts a copy.
_STEP = 12.0
_CAPTION_STYLES = {
    # part: (shape style, paragraph style, kind, own anchor, anchor on the object)
    "title": ("captions-0-shapestyle-Object Title", "captions-0-paragraphstyle-Caption Title", 2, 7, 1),
    "caption": (
        "captions-0-shapestyle-Object Caption",
        "captions-0-paragraphstyle-Caption Text",
        1,
        1,
        7,
    ),
}


class Drawable:
    """An object on a sheet. Positions and sizes are in points from the top left corner."""

    __slots__ = ("_context", "_id", "_store", "sheet")

    def __init__(self, sheet: Sheet, identifier: int) -> None:
        self.sheet = sheet
        self._context = sheet._context
        self._store = sheet._context.store
        self._id = identifier

    # -- the shared record -----------------------------------------------------

    @property
    def _record(self) -> Any:
        return self._store[self._id]

    def _edit(self) -> Any:
        return self._store.edit(self._id)

    @staticmethod
    def _base(record: Any) -> Any:
        while record.DESCRIPTOR.name != "PlacedObject":
            record = record.shape if "shape" in record.DESCRIPTOR.fields_by_name else record.placement
        return record

    @property
    def _drawable(self) -> Any:
        return self._base(self._record)

    def _edit_drawable(self) -> Any:
        return self._base(self._edit())

    # -- place ------------------------------------------------------------------

    @property
    def position(self) -> tuple[float, float]:
        point = self._drawable.frame.position
        return point.x, point.y

    @position.setter
    def position(self, value: tuple[float, float]) -> None:
        point = self._edit_drawable().frame.position
        point.x, point.y = value

    @property
    def size(self) -> tuple[float, float]:
        size = self._drawable.frame.size
        return size.width, size.height

    @size.setter
    def size(self, value: tuple[float, float]) -> None:
        width, height = value
        if width < 0 or height < 0:
            raise ValueError("a size cannot be negative")
        size = self._edit_drawable().frame.size
        size.width, size.height = width, height

    def _lower_end(self) -> float:
        """How far down the object goes."""
        return self.position[1] + self.size[1]

    @property
    def rotation(self) -> float:
        """Angle in degrees, counter-clockwise."""
        return round(self._drawable.frame.angle, 4)

    @rotation.setter
    def rotation(self, degrees: float) -> None:
        self._edit_drawable().frame.angle = degrees % 360

    @property
    def locked(self) -> bool:
        return self._drawable.locked

    @locked.setter
    def locked(self, value: bool) -> None:
        self._edit_drawable().locked = value

    @property
    def keep_proportions(self) -> bool:
        return self._drawable.keep_proportions

    @keep_proportions.setter
    def keep_proportions(self, value: bool) -> None:
        self._edit_drawable().keep_proportions = value

    @property
    def link(self) -> str | None:
        """Web address that a click on the object opens."""
        return self._drawable.link or None

    @link.setter
    def link(self, url: str | None) -> None:
        drawable = self._edit_drawable()
        if url:
            drawable.link = url
        else:
            drawable.ClearField("link")

    @property
    def description(self) -> str | None:
        """Text for people who use a screen reader."""
        return self._drawable.description or None

    @description.setter
    def description(self, text: str | None) -> None:
        drawable = self._edit_drawable()
        if text:
            drawable.description = text
        else:
            drawable.ClearField("description")

    # -- comment ----------------------------------------------------------------

    @property
    def comment(self) -> Comment | None:
        reference = self._drawable.comment.id
        if reference not in self._store:
            return None
        return self._context.comments.read(reference).stored_by(self._set_comment)

    @comment.setter
    def comment(self, value: Comment | str | None) -> None:
        self._set_comment(value)

    def _set_comment(self, value: Comment | str | None) -> None:
        old = self._drawable.comment.id
        drawable = self._edit_drawable()
        if value is None:
            drawable.ClearField("comment")
        else:
            drawable.comment.id = self._context.comments.create(value, self._id)
        self._store.drop(*([old] if old else []))

    # -- title and caption --------------------------------------------------------

    @property
    def title(self) -> str | None:
        """Title shown with the object, or None if it is hidden."""
        return self._caption("title")

    @title.setter
    def title(self, value: str | RichText | None) -> None:
        self._set_caption("title", value)

    @property
    def caption(self) -> str | None:
        """Caption below the object, or None if it is hidden."""
        return self._caption("caption")

    @caption.setter
    def caption(self, value: str | RichText | None) -> None:
        self._set_caption("caption", value)

    def _caption(self, part: str) -> str | None:
        drawable = self._drawable
        reference = getattr(drawable, part).id
        if getattr(drawable, f"{part}_hidden") or reference not in self._store:
            return None
        info = self._store[reference]
        if info.DESCRIPTOR.name != "Caption":
            return None
        return self._context.text.plain(info.shape.text_copy.id)

    def _set_caption(self, part: str, value: str | RichText | None) -> None:
        drawable = self._edit_drawable()
        setattr(drawable, f"{part}_hidden", value is None)
        if value is None:
            return
        old = getattr(drawable, part).id
        if old in self._store and self._store[old].DESCRIPTOR.name == "Caption":
            self._context.text.write(self._store[old].shape.text_copy.id, value)
            return
        shape_style, text_style, kind, anchor, place = _CAPTION_STYLES[part]
        styles = self._context.styles
        storage = self._context.text.create(value, style=styles.by_identifier(text_style) or 0, near=self._id)
        info = new(
            "Caption",
            shape={
                "shape": {
                    "placement": base_record((0, 0), (self.size[0], 0)),
                    "style": {"id": styles.by_identifier(shape_style) or 0},
                    "path": rectangle(self.size[0], 0),
                },
                "text": {"id": storage},
                "text_copy": {"id": storage},
                "is_text_box": True,
            },
            kind=kind,
        )
        info.shape.shape.placement.frame.fixed_sides = 1
        info.shape.shape.placement.parent.id = self._id
        placement = new("CaptionPlacement", point_of_caption=anchor, point_of_object=place)
        info.placement.CopyFrom(self._store.add(placement, near=self._id))
        reference = self._store.add(info, near=self._id)
        getattr(self._edit_drawable(), part).CopyFrom(reference)
        self._store.drop(*([old] if old else []))

    # -- order and life -----------------------------------------------------------

    @property
    def group(self) -> Group | None:
        """The group that the object is in."""
        parent = self._drawable.parent.id
        if parent in self._store and self._store.type_name(parent) == "Group":
            from .wrapping import wrap

            return wrap(self.sheet, parent)  # type: ignore[return-value]
        return None

    def bring_to_front(self) -> None:
        self._reorder(lambda others: [*others, self._id])

    def send_to_back(self) -> None:
        self._reorder(lambda others: [self._id, *others])

    def _reorder(self, place: Callable[[list[int]], list[int]]) -> None:
        holder = self.group or self.sheet
        holder._set_order(place([i for i in holder._order() if i != self._id]))

    def duplicate(self, *, to: Sheet | None = None, at: tuple[float, float] | None = None) -> Self:
        """Copy the object, on the same sheet or ``to`` another one. Without ``at`` it goes a little lower."""
        sheet = to or self.sheet
        made: Self = sheet._copy(self)
        x, y = self.position
        made.position = at or ((x, y) if to else (x + _STEP, y + _STEP))
        return made

    def delete(self) -> None:
        self.sheet._remove(self)

    def _forget(self) -> None:
        """Clean up what lies outside the object. Called before it is deleted."""

    def __repr__(self) -> str:
        return f"<{type(self).__name__} on {self.sheet.name!r}>"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Drawable) and other._store is self._store and other._id == self._id

    def __hash__(self) -> int:
        return hash(self._id)


def geometry(at: tuple[float, float], size: tuple[float, float], angle: float = 0.0) -> Any:
    record = new("Frame", fixed_sides=3, angle=angle)
    record.position.x, record.position.y = at
    record.size.width, record.size.height = size
    return record


def base_record(at: tuple[float, float], size: tuple[float, float]) -> Any:
    """Return the shared part of a new object."""
    return new(
        "PlacedObject",
        frame=geometry(at, size),
        field_3={
            "field_1": 4,
            "field_2": 2,
            "field_3": 1,
            "field_4": 12.0,
            "field_5": 0.5,
            "field_6": 0,
        },
        locked=False,
        keep_proportions=False,
        title_hidden=True,
        caption_hidden=True,
    )
