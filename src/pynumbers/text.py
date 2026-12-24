"""Rich text: paragraphs of styled runs, as in cells, shapes and page headers."""

from __future__ import annotations

import datetime as dt
import itertools
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Literal, get_args

from .core.checks import one_of
from .core.schema import new, stored
from .core.store import ObjectStore
from .styles import CHARACTER_STYLE, LIST_STYLE, TEXT_STYLE, Style, StyleSheet, handled, style_head
from .values import to_seconds

OBJECT_CHARACTER = "\ufffc"
PARAGRAPH_END = "\n"
FieldName = Literal["page_number", "page_count", "date"]
_PARAGRAPH_ONLY = handled(TEXT_STYLE) - handled(CHARACTER_STYLE)


@dataclass(slots=True)
class Run:
    """A stretch of text with one look.

    ``field`` makes the app fill in the text: a page number, page count or date.
    ``comment`` highlights the text and attaches a comment.
    """

    text: str
    style: Style = field(default_factory=Style)
    link: str | None = None
    field: FieldName | None = None
    named_style: str | None = None
    comment: Any = None
    _object: int = 0  # An inline object that pynumbers keeps as it is.


@dataclass(slots=True)
class DropCap:
    """A large first letter. ``lines`` tall, of which ``raised`` stand above the text."""

    lines: int = 3
    raised: int = 0
    characters: int = 1
    padding: float = 0.0


@dataclass(slots=True)
class Paragraph:
    runs: list[Run] = field(default_factory=list)
    style: Style = field(default_factory=Style)
    named_style: str | None = None
    list: str | None = None
    """``"bullet"``, ``"numbered"``, ``"lettered"`` or the name of a list style in the document."""
    level: int = 0
    drop_cap: DropCap | None = None

    @property
    def text(self) -> str:
        return "".join(run.text for run in self.runs)


class RichText:
    """Text with styles, links and lists.

    >>> text = RichText("Total: ").add("42", bold=True, color="red")
    >>> text = text.paragraph("First item", list="bullet").paragraph("Second item", list="bullet")

    ``str(text)`` gives the plain text.
    """

    def __init__(self, text: str = "", **style: Any) -> None:
        self.paragraphs: list[Paragraph] = [Paragraph()]
        if text:
            self.add(text, **style)

    def add(
        self,
        text: str = "",
        *,
        link: str | None = None,
        field: FieldName | None = None,
        named_style: str | None = None,
        comment: Any = None,
        **style: Any,
    ) -> RichText:
        """Append text to the last paragraph. A newline starts a new one.

        ``field`` is "page_number", "page_count" or "date": the app fills it in. ``style`` holds
        parts of :class:`Style`, such as ``bold=True``.
        """
        look = Style.of(style)
        if field:
            one_of(field, get_args(FieldName), "a field")
            text = text or ("1" if field != "date" else f"{dt.date.today():%d. %m. %Y}")
        for number, line in enumerate(text.split(PARAGRAPH_END)):
            if number:
                last = self.paragraphs[-1]
                self.paragraphs.append(Paragraph([], last.style, last.named_style, last.list, last.level))
            if line:
                self.paragraphs[-1].runs.append(Run(line, look, link, field, named_style, comment))
        return self

    def paragraph(
        self,
        text: str = "",
        *,
        named_style: str | None = None,
        list: str | None = None,
        level: int = 0,
        drop_cap: DropCap | None = None,
        **style: Any,
    ) -> RichText:
        """Start a new paragraph. ``list`` names a kind of list: bullet, image, lettered or numbered."""
        if list and list not in _LISTS and list.islower():
            one_of(list, [*_LISTS], "a list")
        made = Paragraph([], Style.of(style), named_style, list, level, drop_cap)
        if len(self.paragraphs) == 1 and not self.paragraphs[0].runs:
            self.paragraphs[0] = made
        else:
            self.paragraphs.append(made)
        return self.add(text) if text else self

    @property
    def runs(self) -> Iterator[Run]:
        for paragraph in self.paragraphs:
            yield from paragraph.runs

    @property
    def links(self) -> list[str]:
        return [run.link for run in self.runs if run.link]

    def __str__(self) -> str:
        return PARAGRAPH_END.join(p.text for p in self.paragraphs)

    def __repr__(self) -> str:
        return f"RichText({str(self)!r})"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, str):
            return str(self) == other
        return isinstance(other, RichText) and self.paragraphs == other.paragraphs

    __hash__ = None  # type: ignore[assignment]


def _length(text: str) -> int:
    """Positions in the file count UTF-16 units."""
    return len(text) if text.isascii() else len(text.encode("utf-16-le")) // 2


# Friendly list names → fixed identifiers of the styles in every theme.
_LISTS = {
    "bullet": "text-1-liststyle-Bullet",
    "image": "text-2-liststyle-Image",
    "lettered": "text-3-liststyle-Lettered",
    "numbered": "text-4-liststyle-Numbered",
}
_NO_LIST = "text-0-liststyle-None"


class TextStorage:
    """Reads and writes ``Text`` objects of a document."""

    def __init__(self, store: ObjectStore, styles: StyleSheet, comments: Any) -> None:
        self._store = store
        self._styles = styles
        self._comments = comments

    # -- read -----------------------------------------------------------------

    def plain(self, identifier: int) -> str:
        return self._store[identifier].text

    def read(self, identifier: int) -> RichText:
        record = self._store[identifier]
        text = record.text
        wide = text.encode("utf-16-le") if not text.isascii() else None

        def cut(begin: int, end: int) -> str:
            return text[begin:end] if wide is None else wide[2 * begin : 2 * end].decode("utf-16-le")

        total = _length(text)
        marks = {
            name: [(e.start, e.object.id) for e in getattr(record, name).runs]
            for name in (
                "paragraph_styles",
                "list_styles",
                "character_styles",
                "fields",
                "page_numbers",
                "comments",
                "drop_cap_styles",
            )
        }
        levels = [(e.start, e.number) for e in record.list_levels.runs]
        attachments = dict(marks["page_numbers"])
        breaks = {0, total}
        for name in ("character_styles", "fields", "comments"):
            breaks.update(at for at, _ in marks[name])
        for at in attachments:
            breaks.update((at, at + 1))
        result = RichText()
        result.paragraphs = []
        begin = 0
        for line in text.split(PARAGRAPH_END):
            end = begin + _length(line)
            paragraph = self._read_paragraph(marks, levels, begin)
            points = sorted({begin, end, *(b for b in breaks if begin < b < end)})
            for left, right in itertools.pairwise(points):
                run = self._read_run(marks, attachments, left, cut(left, right))
                paragraph.runs.append(run)
            result.paragraphs.append(paragraph)
            begin = end + 1
        return result

    def _read_paragraph(self, marks: Any, levels: list[tuple[int, int]], at: int) -> Paragraph:
        paragraph = Paragraph(level=_active(levels, at) or 0)
        style = _active(marks["paragraph_styles"], at)
        if style and style in self._store:
            paragraph.named_style = self._styles.name_of(style)
            root = self._styles.values(self._styles.root_of(style))
            paragraph.style = Style(**{n: v for n, v in self._styles.values(style).items() if root.get(n) != v})
        bullets = _active(marks["list_styles"], at)
        if bullets and bullets in self._store:
            head = style_head(self._store[self._styles.root_of(bullets)])
            names = {identifier: name for name, identifier in _LISTS.items()}
            if head.key != _NO_LIST:
                paragraph.list = names.get(head.key, head.name or None)
        cap = _active(marks["drop_cap_styles"], at)
        if cap and cap in self._store:
            source = self._store[cap].drop_cap.layout
            paragraph.drop_cap = DropCap(
                stored(source, "line_count", 3),
                source.raised_line_count,
                stored(source, "character_count", 1),
                source.padding,
            )
        return paragraph

    def _read_run(self, marks: Any, attachments: dict[int, int], at: int, text: str) -> Run:
        run = Run(text)
        style = _active(marks["character_styles"], at)
        if style and style in self._store:
            root = self._styles.root_of(style)
            named = self._styles.name_of(style)
            run.named_style = named if named != "None" else None
            base = self._styles.values(root) if run.named_style else {}
            values = self._styles.values(style)
            run.style = Style(**{n: v for n, v in values.items() if base.get(n) != v})
        smart = _active(marks["fields"], at)
        if smart and smart in self._store:
            record = self._store[smart]
            kind = record.DESCRIPTOR.name
            if kind == "TextLink":
                run.link = record.url
            elif kind == "DateField":
                run.field = "date"
        inline = attachments.get(at)
        if inline and inline in self._store:
            record = self._store[inline]
            if record.DESCRIPTOR.name == "PageNumber":
                run.field = "page_count" if record.info.field_2 == 1 else "page_number"
            else:
                run._object = inline
        note = _active(marks["comments"], at)
        if note and note in self._store and self._store[note].comment.id:
            run.comment = self._comments.read(self._store[note].comment.id)
        return run

    # -- write ----------------------------------------------------------------

    def create(self, content: RichText | str, *, kind: str = "TEXTBOX", style: int, near: int) -> int:
        """Add a storage. ``style`` is the paragraph style to start from."""
        kinds = {"HEADER": 1, "TEXTBOX": 3, "CELL": 5}
        record = new("Text", kind=kinds[kind], field_10=1)
        record.style_register.id = self._styles.identifier
        record.paragraph_styles.runs.add(start=0, object={"id": style})
        identifier = self._store.add(record, near=near).id
        self.write(identifier, content)
        return identifier

    def write(self, identifier: int, content: RichText | str) -> None:
        """Replace the text. The look of the first paragraph is the start for all others."""
        if isinstance(content, str):
            content = self._like_first(identifier, content)
        record = self._store.edit(identifier)
        first = record.paragraph_styles.runs
        base = self._styles.root_of(first[0].object.id) if first and first[0].object.id else None
        if base is None:
            base = self._styles.by_identifier("paragraph-style-default")
        old = self._owned(record)
        kept = {run._object for run in content.runs if run._object}
        for table in [
            f.name for f, _ in record.ListFields() if f.message_type and "runs" in f.message_type.fields_by_name
        ]:
            record.ClearField(table)
        record.field_4 = 0
        self._fill(record, content, base, identifier)
        self._store.drop(*(old - kept))

    def restyle(self, identifier: int, parts: dict[str, Any]) -> None:
        """Lay style parts over every paragraph, and over runs that set the same parts."""
        content = self.read(identifier)
        look = Style.of(parts)
        for paragraph in content.paragraphs:
            paragraph.style = paragraph.style | look
            for run in paragraph.runs:
                kept = {n: v for n, v in run.style.items() if n not in parts}
                run.style = Style(**kept)
        self.write(identifier, content)

    def _like_first(self, identifier: int, text: str) -> RichText:
        """Wrap plain text in the look that the storage starts with."""
        content = RichText()
        if self._store[identifier].text:
            current = self.read(identifier)
            head = current.paragraphs[0]
            look = head.runs[0] if head.runs else Run("")
            content.paragraphs = [Paragraph([], head.style, head.named_style, head.list, head.level)]
            content.add(text, named_style=look.named_style, **dict(look.style.items()))
        else:
            head = self.read(identifier).paragraphs[0]
            content.paragraphs = [Paragraph([], head.style, head.named_style)]
            content.add(text)
        return content

    @staticmethod
    def _owned(record: Any) -> set[int]:
        tables = (record.fields, record.page_numbers, record.comments)
        return {e.object.id for table in tables for e in table.runs if e.object.id}

    def _fill(self, record: Any, content: RichText, base: int | None, near: int) -> None:
        pieces: list[str] = []
        at = 0
        last: dict[str, int] = {"character_styles": 0, "fields": 0, "comments": 0}

        def mark(table: str, target: int) -> None:
            if last.get(table) != target:
                entries = getattr(record, table).runs
                if at and not entries:  # The app ignores a table that does not start at 0.
                    entries.add(start=0)
                entry = entries.add(start=at)
                if target:
                    entry.object.id = target
                last[table] = target

        for number, paragraph in enumerate(content.paragraphs):
            if number:
                pieces.append(PARAGRAPH_END)
                at += 1
            mark("paragraph_styles", self._paragraph_style(paragraph, base))
            mark("list_styles", self._list_style(paragraph.list))
            record.list_levels.runs.add(start=at, number=paragraph.level, field_3=0)
            if paragraph.drop_cap:
                last["drop_cap_styles"] = 0
                mark("drop_cap_styles", self._drop_cap(paragraph.drop_cap))
            elif "drop_cap_styles" in last:
                mark("drop_cap_styles", 0)
            for run in paragraph.runs:
                text = run.text
                mark("character_styles", self._run_style(run))
                mark("fields", self._smart_field(run, near))
                mark("comments", self._highlight(run, near))
                if run.field in ("page_number", "page_count") or run._object:
                    text = OBJECT_CHARACTER
                    target = run._object or self._page_field(run.field, near)
                    record.page_numbers.runs.add(start=at, object={"id": target})
                pieces.append(text)
                at += _length(text)
            if number < len(content.paragraphs) - 1:
                for table in ("character_styles", "fields", "comments"):
                    mark(table, 0)
        record.list_start_numbers.runs.add(start=0, number=0, field_3=0)
        record.field_24.runs.add(start=0, number=0xFFFF, field_3=0xFFFF)
        record.text = "".join(pieces)

    def _paragraph_style(self, paragraph: Paragraph, base: int | None) -> int:
        if paragraph.named_style:
            base = self._styles.names(TEXT_STYLE).get(paragraph.named_style, base)
        return self._styles.variation(base or 0, dict(paragraph.style.items()))

    def _run_style(self, run: Run) -> int:
        values = dict(run.style.items())
        wrong = values.keys() & _PARAGRAPH_ONLY
        if wrong:
            raise ValueError(f"{', '.join(sorted(wrong))} applies to a paragraph: use .paragraph(...)")
        if run.named_style:
            base: int | None = self._styles.named(CHARACTER_STYLE, run.named_style)
        elif run.link and not values:
            base = self._styles.by_identifier("character-style-hyperlink")
        elif not values:
            return 0
        else:
            base = self._styles.by_identifier("character-style-null")
        return self._styles.variation(base or 0, values)

    def _list_style(self, name: str | None) -> int:
        if name is None or name in _LISTS:
            return self._styles.by_identifier(_LISTS[name] if name else _NO_LIST) or 0
        return self._styles.named(LIST_STYLE, name)

    def _smart_field(self, run: Run, near: int) -> int:
        mark = {"uuid": str(uuid.uuid4()).upper()}
        if run.link:
            made = new("TextLink", info=mark, url=run.link)
        elif run.field == "date":
            made = new("DateField", info=mark, date_length=3, field_5=0, field_6=2)
            made.field_7 = 1
            made.date.seconds = to_seconds(dt.datetime.now())
        else:
            return 0
        return self._store.add(made, near=near).id

    def _page_field(self, name: str | None, near: int) -> int:
        made = new("PageNumber", field_2=0, number_format="decimal")
        made.info.field_2 = 1 if name == "page_count" else 0
        return self._store.add(made, near=near).id

    def _highlight(self, run: Run, near: int) -> int:
        if run.comment is None:
            return 0
        made = new("TextComment", uuid=str(uuid.uuid4()).upper())
        made.comment.id = self._comments.create(run.comment, near)
        return self._store.add(made, near=near).id

    def _drop_cap(self, cap: DropCap) -> int:
        base = self._styles.by_identifier("character-style-null") or 0
        made = new("DropCapStyle")
        made.info.style_register.id = self._styles.identifier
        made.changed_count = 1  # Without it the app drops the settings.
        made.text.SetInParent()
        made.drop_cap.layout.field_1 = 1
        made.drop_cap.layout.line_count = cap.lines
        made.drop_cap.layout.raised_line_count = cap.raised
        made.drop_cap.layout.character_count = cap.characters
        made.drop_cap.layout.padding = cap.padding
        return self._styles._register(made, base)


def _active(marks: list[tuple[int, int]], at: int) -> int | None:
    """Return the mark in force at a position."""
    found = None
    for index, target in marks:
        if index > at:
            break
        found = target
    return found


__all__ = ["DropCap", "Paragraph", "RichText", "Run", "TextStorage"]
