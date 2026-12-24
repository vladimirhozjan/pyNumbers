"""Style: how text, cells and shapes look. StyleSheet: where a document keeps styles."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, fields
from typing import Any, Literal, NamedTuple

from .core.checks import hint
from .core.schema import new, stored
from .core.store import ObjectStore
from .graphics import (
    Color,
    ColorLike,
    FillLike,
    Padding,
    Shadow,
    Stroke,
    StrokeLike,
    fill_from_record,
    fill_to_record,
    parse_fill,
)

Align = Literal["left", "right", "center", "justify", "auto"]
VerticalAlign = Literal["top", "middle", "bottom", "justify"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Style:
    """A set of looks. ``None`` means "not set": the style below decides.

    One class serves cells, text and shapes; each uses the parts that it has.
    """

    # Text
    font: str | None = None
    size: float | None = None
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | Literal["single", "double", "wavy"] | None = None
    strikethrough: bool | Literal["single", "double", "triple"] | None = None
    color: ColorLike | None = None
    text_background: ColorLike | None = None
    script: Literal["normal", "super", "sub"] | None = None
    baseline_shift: float | None = None
    character_spacing: float | None = None
    ligatures: Literal["none", "standard", "all"] | None = None
    capitalization: Literal["none", "all", "small", "title"] | None = None
    text_outline: StrokeLike | None = None
    text_shadow: Shadow | str | None = None
    language: str | None = None
    # Paragraph
    align: Align | None = None
    indent: float | None = None
    first_line_indent: float | None = None
    right_indent: float | None = None
    space_before: float | None = None
    space_after: float | None = None
    line_spacing: float | None = None
    """Lines (1.0 is single)."""
    line_height: float | None = None
    """Exact line height in points; takes the place of ``line_spacing``."""
    tabs: tuple[Tab, ...] | None = None
    paragraph_background: ColorLike | None = None
    rule: StrokeLike | None = None
    """Paragraph border."""
    rule_position: Literal["none", "above", "below", "both", "box"] | None = None
    hyphenate: bool | None = None
    # Cell or shape
    fill: FillLike | None = None
    valign: VerticalAlign | None = None
    wrap: bool | None = None
    padding: Padding | float | None = None
    # Shape or picture
    stroke: StrokeLike | None = None
    shadow: Shadow | str | None = None
    opacity: float | None = None
    reflection: float | None = None
    columns: int | None = None
    shrink_to_fit: bool | None = None

    def __post_init__(self) -> None:
        for name, kinds, what in _PLAIN_PARTS:
            value = getattr(self, name)
            if value is not None and (not isinstance(value, kinds) or (kinds is not bool and isinstance(value, bool))):
                raise TypeError(f"{name} is {what}, not {value!r}")
        for name, parse in _PARSERS.items():
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, parse(value))

    @classmethod
    def of(cls, parts: dict[str, Any]) -> Style:
        """Make a style of named parts, or say which name is wrong."""
        for name in parts:
            if name not in STYLE_NAMES:
                known = _OTHER_NAMES.get(name)
                raise TypeError(
                    f"a style has no part {name!r}" + (f"; use {known!r}" if known else hint(name, STYLE_NAMES))
                )
        return cls(**parts)

    def items(self) -> Iterator[tuple[str, Any]]:
        """Yield the parts that are set."""
        for name in STYLE_NAMES:
            value = getattr(self, name)
            if value is not None:
                yield name, value

    def __or__(self, other: Style) -> Style:
        """Lay another style over this one."""
        return Style(**dict(self.items()) | dict(other.items()))

    def __repr__(self) -> str:
        return f"Style({', '.join(f'{n}={v!r}' for n, v in self.items())})"


@dataclass(frozen=True, slots=True)
class Tab:
    """A tab stop. ``position`` is in points, ``leader`` fills the gap, for example ``"."``."""

    position: float
    align: Literal["left", "center", "right", "decimal"] = "left"
    leader: str = ""


_PARSERS: dict[str, Callable[[Any], Any]] = {
    "color": Color.parse,
    "text_background": Color.parse,
    "text_outline": Stroke.parse,
    "text_shadow": Shadow.parse,
    "paragraph_background": Color.parse,
    "rule": Stroke.parse,
    "fill": parse_fill,
    "padding": Padding.parse,
    "stroke": Stroke.parse,
    "shadow": Shadow.parse,
    "tabs": lambda tabs: tuple(t if isinstance(t, Tab) else Tab(t) for t in tabs),
}
_PLAIN_PARTS = [
    *((name, bool, "True or False") for name in ("bold", "italic", "hyphenate", "wrap", "shrink_to_fit")),
    *((name, (int, float), "a number") for name in ("size", "opacity", "indent", "line_spacing", "line_height")),
]
_OTHER_NAMES = {
    "colour": "color", "text_color": "color", "font_color": "color", "background": "fill", "background_color": "fill",
    "font_size": "size", "font_name": "font", "alignment": "align", "vertical_align": "valign", "border": "stroke",
    "strike": "strikethrough",
}  # fmt: skip
STYLE_NAMES = tuple(f.name for f in fields(Style))


# -- Record fields ------------------------------------------------------------------


class _Property(NamedTuple):
    """One style part: the record field it lives in, and both conversions."""

    field: str
    encode: Callable[[Any, ObjectStore], Any]
    decode: Callable[[Any, ObjectStore], Any]


def _plain(field: str) -> _Property:
    return _Property(field, lambda v, _: v, lambda v, _: round(v, 5) if isinstance(v, float) else v)


def _choice(field: str, *names: str | None, true: int | None = None) -> _Property:
    def encode(value: Any, _store: ObjectStore) -> int:
        if value is True and true is not None:
            return true
        if value is False:
            return 0
        if value not in names or value is None:
            raise ValueError(f"{value!r} is not one of {', '.join(n for n in names if n)}")
        return names.index(value)

    def decode(value: int, _store: ObjectStore) -> Any:
        name = names[value] if value < len(names) else None
        if true is not None:
            return False if value == 0 else True if value == true else name
        return name

    return _Property(field, encode, decode)


def _value(field: str, cls: Any) -> _Property:
    return _Property(field, lambda v, _: v.to_record(), lambda a, _: cls.from_record(a))


def _fill(field: str) -> _Property:
    return _Property(field, fill_to_record, fill_from_record)


_TAB_ALIGN = ("left", "center", "right", "decimal")
_tabs = _Property(
    "tabs",
    lambda tabs, _: new(
        "Tabs",
        tabs=[{"position": t.position, "alignment": _TAB_ALIGN.index(t.align), "leader": t.leader} for t in tabs],
    ),
    lambda a, _: tuple(Tab(t.position, _TAB_ALIGN[t.alignment], t.leader) for t in a.tabs),
)
_ALIGN = ("left", "right", "center", "justify", "auto")
_RULES = {"none": 0, "above": 1, "below": 2, "both": 3, "box": 15}
_VALIGN = ("top", "middle", "bottom", "justify")

_CHARACTER = {
    "font": _plain("font_name"),
    "size": _plain("font_size"),
    "bold": _plain("bold"),
    "italic": _plain("italic"),
    "underline": _choice("underline", None, "single", "double", "wavy", true=1),
    "strikethrough": _choice("strikethrough", None, "single", "double", "triple", true=1),
    "color": _value("color", Color),
    "text_background": _value("background", Color),
    "script": _choice("script", "normal", "super", "sub"),
    "baseline_shift": _plain("baseline_shift"),
    "character_spacing": _plain("character_spacing"),
    "ligatures": _choice("ligatures", "none", "standard", "all"),
    "capitalization": _choice("capitalization", "none", "all", "small", "title"),
    "text_outline": _value("outline", Stroke),
    "text_shadow": _value("shadow", Shadow),
    "language": _plain("language"),
}
_PARAGRAPH = {
    "align": _choice("alignment", *_ALIGN),
    "indent": _plain("left_indent"),
    "first_line_indent": _plain("first_line_indent"),
    "right_indent": _plain("right_indent"),
    "space_before": _plain("space_before"),
    "space_after": _plain("space_after"),
    "line_spacing": _Property(
        "line_spacing",
        lambda v, _: new("LineSpacing", kind=0, amount=v),
        lambda a, _: round(a.amount, 5) if a.kind == 0 else None,
    ),
    "line_height": _Property(
        "line_spacing",
        lambda v, _: new("LineSpacing", kind=2, amount=v),
        lambda a, _: round(a.amount, 5) if a.kind == 2 else None,
    ),
    "tabs": _tabs,
    "paragraph_background": _value("background", Color),
    "rule": _value("border", Stroke),
    "rule_position": _Property(
        "field_45",
        lambda v, _: _RULES[v],
        lambda v, _: next((n for n, code in _RULES.items() if code == v), None),
    ),
    "hyphenate": _plain("hyphenate"),
}
_CELL = {
    "fill": _fill("fill"),
    "valign": _choice("vertical_alignment", *_VALIGN),
    "wrap": _plain("wrap"),
    "padding": _value("padding", Padding),
}
_columns = _Property(
    "columns",
    lambda v, _: new("ShapeColumns", even={"count": v, "gap": 0.04}),
    lambda a, _: a.even.count or None,
)
_SHAPE_TEXT = {
    "valign": _choice("vertical_alignment", *_VALIGN),
    "padding": _value("padding", Padding),
    "columns": _columns,
    "shrink_to_fit": _plain("shrink_to_fit"),
}
_reflection = _Property(
    "reflection",
    lambda v, _: new("Reflection", opacity=v),
    lambda a, _: round(stored(a, "opacity", 0.5), 5),
)
_SHAPE = {
    "fill": _fill("fill"),
    "stroke": _value("stroke", Stroke),
    "opacity": _plain("opacity"),
    "shadow": _value("shadow", Shadow),
    "reflection": _reflection,
}
_MEDIA = {name: _SHAPE[name] for name in ("stroke", "opacity", "shadow", "reflection")}

# Style record type → where its properties are: (path of sub-messages, properties).
_LAYOUT: dict[str, tuple[tuple[str, dict[str, _Property]], ...]] = {
    "CharacterStyle": (("text", _CHARACTER),),
    "ParagraphStyle": (("text", _CHARACTER), ("paragraph", _PARAGRAPH)),
    "CellStyle": (("format", _CELL),),
    "ShapeStyle": (("base.format", _SHAPE), ("text_layout", _SHAPE_TEXT)),
    "ImageStyle": (("format", _MEDIA),),
}
TEXT_STYLE = "ParagraphStyle"
CHARACTER_STYLE = "CharacterStyle"
CELL_STYLE = "CellStyle"
SHAPE_STYLE = "ShapeStyle"
MEDIA_STYLE = "ImageStyle"
LIST_STYLE = "ListStyle"


def style_head(record: Any) -> Any:
    """Return the ``StyleInfo`` inside any style record."""
    head = record
    while head.DESCRIPTOR.name != "StyleInfo":
        head = head.base if head.DESCRIPTOR.name == "ShapeStyle" else head.info
    return head


def _at(record: Any, path: str) -> Any:
    for name in path.split("."):
        record = getattr(record, name)
    return record


def handled(kind: str) -> frozenset[str]:
    """Return the names of the Style parts that a kind of style record can hold."""
    return frozenset(name for _, properties in _LAYOUT[kind] for name in properties)


def write_properties(record: Any, kind: str, values: Mapping[str, Any], store: ObjectStore) -> None:
    """Set style parts on a record."""
    for path, properties in _LAYOUT[kind]:
        target = _at(record, path)
        for name, prop in properties.items():
            if name not in values:
                continue
            value = prop.encode(values[name], store)
            if hasattr(value, "DESCRIPTOR"):
                getattr(target, prop.field).CopyFrom(value)
            else:
                setattr(target, prop.field, value)
            if name in _NULL_FLAGS:
                target.ClearField(_NULL_FLAGS[name])
            if name == "color":  # The app reads this newer field first.
                target.color_fill.color.CopyFrom(value)
        target.SetInParent()


# While one of these flags is there, even as False, the app takes the part as not set.
_NULL_FLAGS = {
    "text_background": "background_is_none",
    "text_outline": "outline_is_none",
    "text_shadow": "shadow_is_none",
    "language": "language_is_none",
    "rule": "border_is_none",
    "paragraph_background": "background_is_none",
}


def read_properties(record: Any, kind: str, store: ObjectStore) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for path, properties in _LAYOUT[kind]:
        source = _at(record, path)
        for name, prop in properties.items():
            if source.HasField(prop.field):
                value = prop.decode(getattr(source, prop.field), store)
                if value is not None:
                    values[name] = value
    return values


# -- Stylesheet ----------------------------------------------------------------------


class StyleSheet:
    """The styles of a document: named ones, and unnamed variations of them."""

    def __init__(self, store: ObjectStore, identifier: int) -> None:
        self._store = store
        self.identifier = identifier
        self._variations: dict[tuple[int, bytes], int] = {}
        self._values: dict[int, dict[str, Any]] = {}
        self._parents: dict[int, Any] | None = None

    def by_identifier(self, name: str) -> int | None:
        """Find a style by its fixed name, such as ``image-0-imageStyle``."""
        for entry in self._store[self.identifier].keys:
            if entry.key == name:
                return entry.style.id
        return None

    def names(self, kind: str) -> dict[str, int]:
        """Return display name → identifier for one kind of style."""
        found: dict[str, int] = {}
        for reference in self._store[self.identifier].styles:
            if reference.id in self._store and self._store.type_name(reference) == kind:
                head = style_head(self._store[reference])
                if head.name and not head.is_child:
                    found.setdefault(head.name, reference.id)
        return found

    def named(self, kind: str, name: str) -> int:
        names = self.names(kind)
        if name not in names:
            raise KeyError(f"no style named {name!r}. This document has: {', '.join(sorted(names))}")
        return names[name]

    def name_of(self, identifier: int) -> str | None:
        """Return the name of a style, or of the named style that it varies."""
        while identifier in self._store:
            head = style_head(self._store[identifier])
            if not head.is_child or not head.parent.id:
                return head.name or None
            identifier = head.parent.id
        return None

    def root_of(self, identifier: int) -> int:
        """Return the style that a variation is based on; any other style returns itself."""
        head = style_head(self._store[identifier])
        while head.is_child and head.parent.id in self._store:
            identifier = head.parent.id
            head = style_head(self._store[identifier])
        return identifier

    def values(self, identifier: int) -> dict[str, Any]:
        """Return every style part that applies, with those of the parents."""
        cached = self._values.get(identifier)
        if cached is None:
            record = self._store[identifier]
            parent = style_head(record).parent.id
            base = self.values(parent) if parent and parent in self._store else {}
            own = read_properties(record, record.DESCRIPTOR.name, self._store)
            cached = self._values[identifier] = base | own
        return cached

    def variation(self, base: int, values: Mapping[str, Any]) -> int:
        """Return a style equal to ``base`` with ``values`` on top. Equal requests share one style."""
        record = self._store[base]
        kind = record.DESCRIPTOR.name
        values = {name: value for name, value in values.items() if name in handled(kind)}
        if not values:
            return base
        root = self.root_of(base)
        made = type(record)()
        if root != base:
            made.CopyFrom(record)
        for name in ("line_spacing", "line_height"):
            if name in values:
                made.paragraph.ClearField("line_spacing")
        head = style_head(made)
        head.Clear()
        head.parent.id = root
        head.is_child = True
        head.style_register.id = self.identifier
        write_properties(made, kind, values, self._store)
        self._count_overrides(made, kind)
        key = root, made.SerializeToString(deterministic=True)
        found = self._variations.get(key)
        if found is None:
            found = self._variations[key] = self._register(made, root)
        return found

    def new_variation(self, base: int) -> int:
        """Return a new variation, equal to a style of any kind, for one owner to change."""
        made = type(self._store[base])()
        if self.root_of(base) != base:
            made.CopyFrom(self._store[base])
        head = style_head(made)
        head.Clear()
        head.parent.id = self.root_of(base)
        head.is_child = True
        head.style_register.id = self.identifier
        return self._register(made, head.parent.id)

    def detached(self, base: int, values: Mapping[str, Any], near: int) -> int:
        """Add a style of the same kind as ``base`` that holds only ``values``, outside the stylesheet."""
        kind = self._store[base].DESCRIPTOR.name
        made = type(self._store[base])()
        style_head(made).SetInParent()
        write_properties(made, kind, values, self._store)
        self._count_overrides(made, kind)
        return self._store.add(made, near=near).id

    def own_values(self, identifier: int) -> dict[str, Any]:
        """Return only what the style sets itself."""
        record = self._store[identifier]
        return read_properties(record, record.DESCRIPTOR.name, self._store)

    def _count_overrides(self, record: Any, kind: str) -> None:
        counts: dict[str, int] = {}
        for path, properties in _LAYOUT[kind]:
            target, owner = _at(record, path), path.rpartition(".")[0]
            used = len({p.field for p in properties.values() if target.HasField(p.field)})
            counts[owner] = counts.get(owner, 0) + used
        for owner, count in counts.items():
            (_at(record, owner) if owner else record).changed_count = count

    def add_named(self, kind: str, name: str, base: int, values: Mapping[str, Any]) -> int:
        """Create a named style that starts as a copy of ``base``."""
        if name in self.names(kind):
            raise ValueError(f"a style named {name!r} exists already")
        record = self._store[base]
        made = type(record)()
        merged = {n: v for n, v in (self.values(base) | dict(values)).items() if n in handled(kind)}
        head = style_head(made)
        head.name = name
        head.style_register.id = self.identifier
        root = self.root_of(base)
        head.parent.id = root
        write_properties(made, kind, merged, self._store)
        self._count_overrides(made, kind)
        return self._register(made, root)

    def _register(self, record: Any, parent: int) -> int:
        reference = self._store.add(record, near=self.identifier)
        sheet = self._store.edit(self.identifier)
        sheet.styles.add().CopyFrom(reference)
        if self._parents is None:
            self._parents = {e.parent.id: e for e in sheet.families}
        entry = self._parents.get(parent)
        if entry is None:
            entry = sheet.families.add(parent={"id": parent})
            self._parents[parent] = entry
        entry.children.add().CopyFrom(reference)
        return reference.id

    def change(self, identifier: int, values: Mapping[str, Any]) -> None:
        """Change a style itself, for everything that uses it."""
        record = self._store.edit(identifier)
        kind = record.DESCRIPTOR.name
        write_properties(record, kind, values, self._store)
        self._count_overrides(record, kind)
        self._values.clear()
