"""Page setup of a sheet, for print and PDF."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from .core.checks import one_of
from .graphics import Padding
from .text import RichText

if TYPE_CHECKING:
    from .sheet import Sheet


class Band:
    """A page header or footer with three parts: ``page.footer.center = "Draft"``."""

    __slots__ = ("_field", "_page")

    def __init__(self, page: PageSetup, field: str) -> None:
        self._page = page
        self._field = field

    def _read(self, part: int) -> RichText:
        storage = getattr(self._page._sheet._record, self._field)[part].id
        return self._page._sheet._context.text.read(storage)

    def _write(self, part: int, text: RichText | str) -> None:
        storage = getattr(self._page._sheet._record, self._field)[part].id
        self._page._sheet._context.text.write(storage, text)

    left = property(lambda self: self._read(0), lambda self, text: self._write(0, text))
    center = property(lambda self: self._read(1), lambda self, text: self._write(1, text))
    right = property(lambda self: self._read(2), lambda self, text: self._write(2, text))


def _setting(field: str, doc: str) -> Any:
    def read(self: PageSetup) -> Any:
        value = getattr(self._sheet._record, field)
        return round(value, 4) if isinstance(value, float) else value

    def write(self: PageSetup, value: Any) -> None:
        setattr(self._sheet._edit(), field, value)

    return property(read, write, doc=doc)


class PageSetup:
    __slots__ = ("_sheet",)

    def __init__(self, sheet: Sheet) -> None:
        self._sheet = sheet

    portrait = _setting("portrait", "Portrait if True, landscape if False.")
    fit_to_width = _setting("fit_to_width", "Scale the content to the page width.")
    scale = _setting("scale", "Content scale; 1.0 is full size.")
    print_backgrounds = _setting("print_backgrounds", "Print the sheet background.")
    print_comments = _setting("print_comments", "Print comments.")
    header_inset = _setting("header_inset", "Distance of the header from the page edge, in points.")
    footer_inset = _setting("footer_inset", "Distance of the footer from the page edge, in points.")

    @property
    def margins(self) -> Padding:
        margins = self._sheet._record.margins
        return Padding(*(round(v, 3) for v in (margins.top, margins.right, margins.bottom, margins.left)))

    @margins.setter
    def margins(self, value: Padding | float) -> None:
        padding, margins = Padding.parse(value), self._sheet._edit().margins
        margins.top, margins.right = padding.top, padding.right
        margins.bottom, margins.left = padding.bottom, padding.left

    @property
    def order(self) -> Literal["down", "across"]:
        """Order of the pages of a wide sheet."""
        return "down" if self._sheet._record.order == 0 else "across"

    @order.setter
    def order(self, value: Literal["down", "across"]) -> None:
        self._sheet._edit().order = one_of(value, ("down", "across"), "order")

    @property
    def right_to_left(self) -> bool:
        return self._sheet._record.right_to_left == 1

    @right_to_left.setter
    def right_to_left(self, value: bool) -> None:
        self._sheet._edit().right_to_left = int(value)

    @property
    def first_page_number(self) -> int | None:
        """Number of the first page, or None to continue from the sheet before."""
        record = self._sheet._record
        return record.first_page_number if record.has_first_page_number else None

    @first_page_number.setter
    def first_page_number(self, number: int | None) -> None:
        record = self._sheet._edit()
        record.has_first_page_number = number is not None
        record.first_page_number = number or 1

    @property
    def header(self) -> Band:
        return Band(self, "header_texts")

    @property
    def footer(self) -> Band:
        return Band(self, "footer_texts")
