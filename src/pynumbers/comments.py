"""Comments and replies on cells, objects and text."""

from __future__ import annotations

import datetime as dt
import getpass
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .core.schema import new
from .core.store import DOCUMENT_ID, ObjectStore, new_uuid
from .graphics import Color
from .values import from_seconds, to_seconds

_AUTHOR_COLORS = ("#faef5a", "#a7e163", "#8ed4fb", "#fbb1d4", "#d3b5fb", "#fcc46b", "#d6d6d6")


@dataclass
class Comment:
    """A comment. ``replies`` answer it; a reply has no replies of its own.

    >>> table["B2"].comment = "Check this"
    >>> table["B2"].comment.reply("Done")
    """

    text: str
    author: str = field(default_factory=getpass.getuser)
    created: dt.datetime = field(default_factory=lambda: dt.datetime.now().replace(microsecond=0))
    replies: Sequence[Comment] = ()
    _stored: Callable[[Comment], None] | None = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self.replies = tuple(self.replies)

    def __setattr__(self, name: str, value: Any) -> None:
        object.__setattr__(self, name, value)
        if name != "_stored" and getattr(self, "_stored", None):
            self._stored(self)  # type: ignore[misc]

    def stored_by(self, store: Callable[[Comment], None]) -> Comment:
        """Pass every later change of this comment and its replies to the document."""
        for reply in self.replies:
            reply._stored = lambda _: store(self)
        self._stored = store
        return self

    @classmethod
    def parse(cls, value: Comment | str) -> Comment:
        return value if isinstance(value, Comment) else cls(value)

    def reply(self, text: str, **details: Any) -> Comment:
        """Add a reply and return this comment."""
        self.replies = (*self.replies, Comment(text, **details))
        if self._stored:
            self.stored_by(self._stored)
        return self


class CommentStorage:
    def __init__(self, store: ObjectStore) -> None:
        self._store = store
        self._authors: dict[str, int] | None = None

    def read(self, identifier: int) -> Comment:
        record = self._store[identifier]
        author = record.author.id
        return Comment(
            record.text,
            self._store[author].name if author in self._store else "",
            from_seconds(record.date.seconds),
            tuple(self.read(r.id) for r in record.replies),
        )

    def create(self, comment: Comment | str, near: int) -> int:
        comment = Comment.parse(comment)
        record = new("Comment", text=comment.text, uuid=new_uuid())
        record.date.seconds = to_seconds(comment.created)
        record.author.id = self._author(comment.author)
        for reply in comment.replies:
            record.replies.add(id=self.create(reply, near))
        return self._store.add(record, near=near).id

    def _author(self, name: str) -> int:
        store = self._store
        homes = store.find("Authors")
        if not homes:
            made = store.add(new("Authors"), component="AnnotationAuthorStorage")
            store.edit(DOCUMENT_ID).settings.language_settings.authors.CopyFrom(made)
            homes = [made.id]
        home = store[homes[0]]
        if self._authors is None:
            self._authors = {store[r].name: r.identifier for r in home.authors}
        if name not in self._authors:
            color = Color.parse(_AUTHOR_COLORS[len(self._authors) % len(_AUTHOR_COLORS)])
            author = new("Author", name=name, color=color.to_record(), field_4=0)
            reference = store.add(author, near=homes[0])
            store.edit(homes[0]).authors.add().CopyFrom(reference)
            self._authors[name] = reference.id
        return self._authors[name]
