"""Object store: every object of a document, by identifier.

Objects are decoded on first use. Only components that hold a changed object are
encoded again on save; all others are written back byte for byte, so parts of a
document that pynumbers does not understand survive an edit.
"""

from __future__ import annotations

import hashlib
import secrets
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from typing import Any

from ..errors import FormatError
from . import codec, refs
from .schema import TYPE_IDS, TYPE_NAMES, class_for_type, message_class, new

DOCUMENT_ID = 1
METADATA_ID = 2
_INDEX, _SUFFIX = "Index/", ".iwa"
_METADATA = "Metadata"

# The app keeps a stable UUID for objects of these types.
_UUID_TYPES = frozenset(
    [
        "AxisSettings",
        "AxisStyle",
        "Caption",
        "CellStyle",
        "CharacterStyle",
        "ChartObject",
        "ChartPreset",
        "ChartSettings",
        "ChartStyle",
        "Connector",
        "Document",
        "Drawing",
        "DropCapStyle",
        "FormSheet",
        "Group",
        "Guides",
        "Image",
        "ImageMask",
        "ImageStyle",
        "LegendSettings",
        "LegendStyle",
        "ListStyle",
        "Movie",
        "NoCaption",
        "ParagraphStyle",
        "ReferenceLineSettings",
        "ReferenceLineStyle",
        "SeriesSettings",
        "SeriesStyle",
        "Shape",
        "ShapeStyle",
        "Sheet",
        "SheetStyle",
        "Table",
        "TableObject",
        "TablePresetHolder",
        "TableStyle",
        "TemplateStylesRecord",
        "Text",
    ]
)

# Format version that the app writes for each type, where it is not the usual one.
_VERSIONS = {
    "FormulaHolder": (3, 2, 10),
    "Table": (3, 2, 10),
    "GroupRows": (3, 2, 10),
    "GroupRowFormats": (3, 2, 10),
    "RowOrder": (3, 2, 10),
    "NoCaption": (10, 1, 0),
    "Caption": (10, 1, 0),
    "CaptionPlacement": (10, 1, 0),
    "TablePreset": (2, 4, 0),
    "PivotLines": (11, 2, 6),
}
_USUAL_VERSION = (1, 0, 5)


def new_uuid() -> Any:
    """Return a random ``Uuid``. The low word has room for derived identifiers."""
    return new("Uuid", low=secrets.randbits(64) & ~0xFFF | 1 << 63, high=secrets.randbits(64) | 1)


class Record:
    """One object: its header, payload and, once used, its decoded message."""

    __slots__ = ("_message", "component", "dirty", "info", "payload")

    def __init__(self, info: Any, payload: bytes, component: Component, message: Any = None) -> None:
        self.info = info
        self.payload = payload
        self.component = component
        self.dirty = False
        self._message = message

    @property
    def type_name(self) -> str:
        return TYPE_NAMES.get(self.info.parts[0].type, "")

    @property
    def message(self) -> Any:
        if self._message is None:
            head = self.info.parts[0]
            cls = class_for_type(head.type)
            if cls is None:
                raise FormatError(f"unknown object type {head.type}")
            self._message = cls.FromString(self.payload[: head.length])
        return self._message

    def references(self) -> refs.References:
        """References of this object. An unchanged object answers from its header."""
        if self.dirty:
            return refs.collect(self.message)
        head = self.info.parts[0]
        return refs.References(strong=set(head.object_ids), data=Counter(head.file_ids))

    def encode(self) -> None:
        """Bring the header and payload in step with the decoded message."""
        head = self.info.parts[0]
        body = self.message.SerializePartialToString()
        found = refs.collect(self.message)
        self.payload = body + self.payload[head.length :]
        head.length = len(body)
        head.object_ids[:] = sorted(found.strong)
        head.file_ids[:] = sorted(found.data)
        self.dirty = False


class Component:
    """One ``.iwa`` file. ``raw`` holds its bytes for as long as nothing changed."""

    __slots__ = ("identifier", "locator", "raw", "records")

    def __init__(self, identifier: int, locator: str, raw: bytes | None = None) -> None:
        self.identifier = identifier
        self.locator = locator
        self.raw = raw
        self.records: dict[int, Record] = {}

    @property
    def path(self) -> str:
        return f"{_INDEX}{self.locator}{_SUFFIX}"


class ObjectStore:
    def __init__(self, files: dict[str, bytes]) -> None:
        self._records: dict[int, Record] = {}
        self._components: dict[int, Component] = {}
        self._removed_components: set[int] = set()
        self.files: dict[str, bytes] = {}
        for name, data in files.items():
            if name.startswith(_INDEX) and name.endswith(_SUFFIX):
                self._load_component(name[len(_INDEX) : -len(_SUFFIX)], data)
            else:
                self.files[name] = data
        if DOCUMENT_ID not in self._records or METADATA_ID not in self._records:
            raise FormatError("not a Numbers document")
        self.metadata = self[METADATA_ID]
        self._next_id = max(self.metadata.highest_object_id, max(self._records)) + 1

    def _load_component(self, locator: str, raw: bytes) -> None:
        records = codec.split_records(codec.decompress(raw))
        if not records:
            return
        component = Component(records[0][0].id, locator, raw)
        for info, payload in records:
            record = Record(info, payload, component)
            component.records[info.id] = self._records[info.id] = record
        self._components[component.identifier] = component

    # -- access ---------------------------------------------------------------

    def __getitem__(self, identifier: Any) -> Any:
        """Return a message for reading. Accepts an identifier or a ``ObjectLink``."""
        return self._records[getattr(identifier, "id", identifier)].message

    def __contains__(self, identifier: Any) -> bool:
        return getattr(identifier, "identifier", identifier) in self._records

    def __iter__(self) -> Iterator[int]:
        return iter(self._records)

    def __len__(self) -> int:
        return len(self._records)

    def edit(self, identifier: Any) -> Any:
        """Return a message for writing."""
        record = self._records[getattr(identifier, "id", identifier)]
        record.dirty = True
        record.component.raw = None
        return record.message

    def type_name(self, identifier: Any) -> str:
        return self._records[getattr(identifier, "id", identifier)].type_name

    def find(self, type_name: str) -> list[int]:
        """Return the identifiers of every object of a type."""
        return [i for i, record in self._records.items() if record.type_name == type_name]

    def raw_payload(self, identifier: int) -> bytes:
        return self._records[identifier].payload

    # -- change ---------------------------------------------------------------

    def new_id(self) -> int:
        identifier = self._next_id
        self._next_id += 1
        return identifier

    def add(self, message: Any, *, near: int | None = None, component: str | None = None) -> Any:
        """Add an object and return a ``ObjectLink`` to it.

        ``near`` puts it in the component of an existing object. ``component``
        starts a new component with that locator, such as ``"Tables/Tile"``.
        """
        identifier = self.new_id()
        self._insert(identifier, message, near, component)
        return new("ObjectLink", id=identifier)

    def _insert(self, identifier: int, message: Any, near: int | None, component: str | None) -> None:
        if component is not None:
            home = Component(identifier, f"{component}-{identifier}")
            self._components[identifier] = home
        else:
            home = self._records[DOCUMENT_ID if near is None else near].component
            home.raw = None
        name = message.DESCRIPTOR.name
        info = codec.Header(id=identifier)
        info.parts.add(type=TYPE_IDS[name], version=_VERSIONS.get(name, _USUAL_VERSION), length=0)
        record = Record(info, b"", home, message)
        record.dirty = True
        home.records[identifier] = self._records[identifier] = record

    def copy_graph(
        self,
        root: int,
        *,
        source: ObjectStore | None = None,
        shared: Callable[[int, str], int | None] = lambda _id, _name: None,
        near: int | None = None,
    ) -> dict[int, int]:
        """Copy an object and everything it owns. Return old identifier → new identifier.

        ``shared(id, type name)`` returns the identifier to use in place of a copy,
        for objects such as styles that the copy must share with the document.
        """
        source = source or self
        mapping: dict[int, int] = {}
        copied: list[int] = []
        todo = [root]
        while todo:
            old = todo.pop()
            if old in mapping or old not in source._records:
                continue
            target = shared(old, source.type_name(old))
            if target is not None:
                mapping[old] = target
                continue
            mapping[old] = self.new_id()
            copied.append(old)
            todo.extend(source._records[old].references().strong)
        for old in copied:
            record = source._records[old]
            message = type(record.message)()
            message.CopyFrom(record.message)
            refs.remap(message, mapping)
            home = record.component
            own_file = home.identifier == old and home.locator.startswith("Tables/")
            locator = "Tables/" + home.locator.removeprefix("Tables/").split("-")[0] if own_file else None
            self._insert(mapping[old], message, near, locator)
        return mapping

    def _closure(self, roots: Iterable[int]) -> set[int]:
        seen: set[int] = set()
        todo = list(roots)
        while todo:
            identifier = todo.pop()
            if identifier in seen or identifier not in self._records:
                continue
            seen.add(identifier)
            todo.extend(self._records[identifier].references().strong)
        return seen

    def drop(self, *roots: int) -> set[int]:
        """Delete objects, and what only they own. Unlink them first."""
        doomed = self._closure(roots)
        doomed -= self._closure([DOCUMENT_ID, METADATA_ID])
        datas: set[int] = set()
        for identifier in doomed:
            record = self._records.pop(identifier)
            datas.update(record.references().data)
            home = record.component
            del home.records[identifier]
            home.raw = None
            if not home.records:
                self._components.pop(home.identifier, None)
        if doomed:
            self._forget_weak_links(doomed)
        if datas:
            self.drop_data(*datas)
        return doomed

    def _forget_weak_links(self, doomed: set[int]) -> None:
        for identifier in self.find("ObjectContainer"):
            if any(r.id in doomed for r in self[identifier].objects):
                container = self.edit(identifier)
                kept = [r for r in container.objects if r.identifier not in doomed]
                del container.objects[:]
                container.objects.extend(kept)

    # -- media ----------------------------------------------------------------

    def data_info(self, identifier: Any) -> Any:
        identifier = getattr(identifier, "id", identifier)
        return next((d for d in self.metadata.files if d.id == identifier), None)

    def data_bytes(self, identifier: Any) -> bytes | None:
        """Return the content of an embedded file. Files that ship with the app give None."""
        info = self.data_info(identifier)
        return self.files.get(f"Data/{info.name}") if info and info.name else None

    def add_data(self, content: bytes, file_name: str) -> Any:
        """Embed a file once per content and return a ``FileLink``."""
        digest = hashlib.sha1(content, usedforsecurity=False).digest()
        for info in self.metadata.files:
            if info.digest == digest and info.name:
                return new("FileLink", id=info.id)
        identifier = max((d.id for d in self.metadata.files), default=0) + 1
        stem, dot, suffix = file_name.rpartition(".")
        stored = f"{stem}-{identifier}.{suffix}" if dot else f"{file_name}-{identifier}"
        self.edit(METADATA_ID).files.add(
            id=identifier,
            digest=digest,
            short_name=file_name,
            name=stored,
            length=len(content),
        )
        self.files[f"Data/{stored}"] = content
        return new("FileLink", id=identifier)

    def drop_data(self, *candidates: int) -> None:
        """Remove embedded files that nothing uses any more."""
        used: set[int] = set()
        for record in self._records.values():
            used.update(record.references().data)
        unused = set(candidates) - used
        kept = []
        for info in self.metadata.files:
            if info.id in unused:
                self.files.pop(f"Data/{info.name}", None)
            else:
                kept.append(info)
        metadata = self.edit(METADATA_ID)
        del metadata.files[:]
        metadata.files.extend(kept)

    # -- save -----------------------------------------------------------------

    def to_files(self) -> dict[str, bytes]:
        """Encode the document and return its package files."""
        metadata_home = self._records[METADATA_ID].component
        changed = [c for c in self._components.values() if c.raw is None and c is not metadata_home]
        for component in changed:
            for record in component.records.values():
                if record.dirty:
                    record.encode()
            component.raw = self._encode(component)
        self._update_metadata(changed)
        self._records[METADATA_ID].encode()
        for record in metadata_home.records.values():
            if record.dirty:
                record.encode()
        metadata_home.raw = self._encode(metadata_home)
        files = {c.path: c.raw for c in self._components.values()}
        return {**files, **self.files}  # type: ignore[dict-item]

    @staticmethod
    def _encode(component: Component) -> bytes:
        return codec.compress(codec.join_records((r.info, r.payload) for r in component.records.values()))

    def _update_metadata(self, changed: list[Component]) -> None:
        metadata = self.edit(METADATA_ID)
        metadata.highest_object_id = self._next_id - 1
        kept = [c for c in metadata.components if c.id in self._components]
        if len(kept) != len(metadata.components):
            kept = [type(c).FromString(c.SerializeToString()) for c in kept]
            del metadata.components[:]
            metadata.components.extend(kept)
        infos = {c.id: c for c in metadata.components}
        template = infos.get(DOCUMENT_ID)
        for component in changed:
            info = infos.get(component.identifier)
            if info is None:
                info = metadata.components.add(
                    id=component.identifier,
                    short_name=component.locator.rsplit("-", 1)[0],
                    name=component.locator,
                    saved_at=metadata.save_count,
                )
                if template is not None:
                    info.needed_version[:] = template.needed_version
                    info.full_version[:] = template.full_version
            self._describe(component, info)

    def _describe(self, component: Component, info: Any) -> None:
        """List the links that leave a component, and the UUIDs of its objects."""
        links: dict[int, bool] = {}
        datas: dict[int, list[tuple[int, int]]] = {}
        uuids = {e.object_id: e for e in info.object_uuids}
        for identifier, record in component.records.items():
            known = class_for_type(record.info.parts[0].type)
            # The header of an object also lists its links, but not which of them are weak.
            found = refs.collect(record.message) if known else record.references()
            for target in found.strong:
                links[target] = False
            for target in found.weak:
                links.setdefault(target, True)
            for data, count in found.data.items():
                datas.setdefault(data, []).append((identifier, count))
            if identifier not in uuids and record.type_name in _UUID_TYPES:
                info.object_uuids.add(object_id=identifier, uuid=new_uuid())
        stale = [e for e in info.object_uuids if e.object_id not in component.records]
        for entry in stale:
            info.object_uuids.remove(entry)
        del info.links[:]
        for target, weak in links.items():
            record = self._records.get(target)
            if record is None or record.component is component:
                continue
            link = info.links.add(component_id=record.component.identifier)
            if record.component.identifier != target:
                link.object_id = target
            if weak:
                link.is_loose = True
        del info.file_uses[:]
        for data, owners in datas.items():
            info.file_uses.add(
                file_id=data,
                users=[{"object_id": owner, "count": count} for owner, count in owners],
            )


__all__ = ["DOCUMENT_ID", "METADATA_ID", "ObjectStore", "message_class", "new", "new_uuid"]
