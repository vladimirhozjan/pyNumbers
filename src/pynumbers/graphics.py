"""Colours, fills, lines and shadows: plain values that styles are made of."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from .core.schema import new, stored
from .core.store import ObjectStore

_NAMED = {
    "aliceblue": 0xF0F8FF, "antiquewhite": 0xFAEBD7, "aqua": 0x00FFFF, "aquamarine": 0x7FFFD4, "azure": 0xF0FFFF,
    "beige": 0xF5F5DC, "bisque": 0xFFE4C4, "black": 0x000000, "blanchedalmond": 0xFFEBCD, "blue": 0x0000FF,
    "blueviolet": 0x8A2BE2, "brown": 0xA52A2A, "burlywood": 0xDEB887, "cadetblue": 0x5F9EA0, "chartreuse": 0x7FFF00,
    "chocolate": 0xD2691E, "coral": 0xFF7F50, "cornflowerblue": 0x6495ED, "cornsilk": 0xFFF8DC, "crimson": 0xDC143C,
    "cyan": 0x00FFFF, "darkblue": 0x00008B, "darkcyan": 0x008B8B, "darkgoldenrod": 0xB8860B, "darkgray": 0xA9A9A9,
    "darkgreen": 0x006400, "darkgrey": 0xA9A9A9, "darkkhaki": 0xBDB76B, "darkmagenta": 0x8B008B,
    "darkolivegreen": 0x556B2F, "darkorange": 0xFF8C00, "darkorchid": 0x9932CC, "darkred": 0x8B0000,
    "darksalmon": 0xE9967A, "darkseagreen": 0x8FBC8F, "darkslateblue": 0x483D8B, "darkslategray": 0x2F4F4F,
    "darkslategrey": 0x2F4F4F, "darkturquoise": 0x00CED1, "darkviolet": 0x9400D3, "deeppink": 0xFF1493,
    "deepskyblue": 0x00BFFF, "dimgray": 0x696969, "dimgrey": 0x696969, "dodgerblue": 0x1E90FF,
    "firebrick": 0xB22222, "floralwhite": 0xFFFAF0, "forestgreen": 0x228B22, "fuchsia": 0xFF00FF,
    "gainsboro": 0xDCDCDC, "ghostwhite": 0xF8F8FF, "gold": 0xFFD700, "goldenrod": 0xDAA520, "gray": 0x808080,
    "green": 0x008000, "greenyellow": 0xADFF2F, "grey": 0x808080, "honeydew": 0xF0FFF0, "hotpink": 0xFF69B4,
    "indianred": 0xCD5C5C, "indigo": 0x4B0082, "ivory": 0xFFFFF0, "khaki": 0xF0E68C, "lavender": 0xE6E6FA,
    "lavenderblush": 0xFFF0F5, "lawngreen": 0x7CFC00, "lemonchiffon": 0xFFFACD, "lightblue": 0xADD8E6,
    "lightcoral": 0xF08080, "lightcyan": 0xE0FFFF, "lightgoldenrodyellow": 0xFAFAD2, "lightgray": 0xD3D3D3,
    "lightgreen": 0x90EE90, "lightgrey": 0xD3D3D3, "lightpink": 0xFFB6C1, "lightsalmon": 0xFFA07A,
    "lightseagreen": 0x20B2AA, "lightskyblue": 0x87CEFA, "lightslategray": 0x778899, "lightslategrey": 0x778899,
    "lightsteelblue": 0xB0C4DE, "lightyellow": 0xFFFFE0, "lime": 0x00FF00, "limegreen": 0x32CD32, "linen": 0xFAF0E6,
    "magenta": 0xFF00FF, "maroon": 0x800000, "mediumaquamarine": 0x66CDAA, "mediumblue": 0x0000CD,
    "mediumorchid": 0xBA55D3, "mediumpurple": 0x9370DB, "mediumseagreen": 0x3CB371, "mediumslateblue": 0x7B68EE,
    "mediumspringgreen": 0x00FA9A, "mediumturquoise": 0x48D1CC, "mediumvioletred": 0xC71585,
    "midnightblue": 0x191970, "mintcream": 0xF5FFFA, "mistyrose": 0xFFE4E1, "moccasin": 0xFFE4B5,
    "navajowhite": 0xFFDEAD, "navy": 0x000080, "oldlace": 0xFDF5E6, "olive": 0x808000, "olivedrab": 0x6B8E23,
    "orange": 0xFFA500, "orangered": 0xFF4500, "orchid": 0xDA70D6, "palegoldenrod": 0xEEE8AA, "palegreen": 0x98FB98,
    "paleturquoise": 0xAFEEEE, "palevioletred": 0xDB7093, "papayawhip": 0xFFEFD5, "peachpuff": 0xFFDAB9,
    "peru": 0xCD853F, "pink": 0xFFC0CB, "plum": 0xDDA0DD, "powderblue": 0xB0E0E6, "purple": 0x800080,
    "rebeccapurple": 0x663399, "red": 0xFF0000, "rosybrown": 0xBC8F8F, "royalblue": 0x4169E1,
    "saddlebrown": 0x8B4513, "salmon": 0xFA8072, "sandybrown": 0xF4A460, "seagreen": 0x2E8B57, "seashell": 0xFFF5EE,
    "sienna": 0xA0522D, "silver": 0xC0C0C0, "skyblue": 0x87CEEB, "slateblue": 0x6A5ACD, "slategray": 0x708090,
    "slategrey": 0x708090, "snow": 0xFFFAFA, "springgreen": 0x00FF7F, "steelblue": 0x4682B4, "tan": 0xD2B48C,
    "teal": 0x008080, "thistle": 0xD8BFD8, "tomato": 0xFF6347, "turquoise": 0x40E0D0, "violet": 0xEE82EE,
    "wheat": 0xF5DEB3, "white": 0xFFFFFF, "whitesmoke": 0xF5F5F5, "yellow": 0xFFFF00, "yellowgreen": 0x9ACD32,
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Color:
    """A colour with channels from 0 to 1.

    Everywhere a colour is expected, ``"red"``, ``"#ff8800"``, ``"#ff880080"``
    (with opacity) and ``(255, 136, 0)`` work too.
    """

    red: float
    green: float
    blue: float
    alpha: float = 1.0
    wide_gamut: bool = False

    def __post_init__(self) -> None:
        # The file keeps about seven digits. Equal colours stay equal after a save.
        for part in ("red", "green", "blue", "alpha"):
            object.__setattr__(self, part, round(getattr(self, part), 6))

    @classmethod
    def parse(cls, value: ColorLike) -> Color:
        if isinstance(value, Color):
            return value
        if isinstance(value, (tuple, list)) and len(value) in (3, 4):
            is_share = any(isinstance(part, float) and 0 < part < 1 for part in value[:3])
            if (
                is_share
                or not all(0 <= part <= 255 for part in value[:3])
                or (len(value) == 4 and not 0 <= value[3] <= 1)
            ):
                raise ValueError(
                    f"not a colour: {value!r}. Give red, green and blue from 0 to 255 and opacity from 0 to 1, "
                    "or use Color(1, 0.5, 0)"
                )
            alpha = value[3] if len(value) == 4 else 1.0
            return cls(value[0] / 255, value[1] / 255, value[2] / 255, alpha)
        if isinstance(value, str):
            name = value.strip().lower()
            if name in _NAMED:
                number = _NAMED[name]
                return cls((number >> 16) / 255, (number >> 8 & 255) / 255, (number & 255) / 255)
            digits = name.removeprefix("#")
            if len(digits) in (3, 4):
                digits = "".join(d * 2 for d in digits)
            if name.startswith("#") and len(digits) in (6, 8):
                try:
                    return cls(*(b / 255 for b in bytes.fromhex(digits)))
                except ValueError:
                    pass
        raise ValueError(f"not a colour: {value!r}. Use a name, '#rrggbb' or (red, green, blue) from 0 to 255")

    @property
    def hex(self) -> str:
        parts = [self.red, self.green, self.blue] + ([self.alpha] if self.alpha < 1 else [])
        return "#" + "".join(f"{round(min(max(p, 0), 1) * 255):02x}" for p in parts)

    def with_alpha(self, alpha: float) -> Color:
        return replace(self, alpha=alpha)

    def to_record(self) -> Any:
        return new(
            "Color",
            kind=1,
            red=self.red,
            green=self.green,
            blue=self.blue,
            alpha=self.alpha,
            color_space=2 if self.wide_gamut else 1,
            field_13=1.0,
        )

    @classmethod
    def from_record(cls, record: Any) -> Color:
        channels = (round(c, 6) for c in (record.red, record.green, record.blue, stored(record, "alpha", 1.0)))
        return cls(*channels, record.color_space == 2)


ColorLike = Color | str | tuple[int, int, int] | tuple[int, int, int, float]


@dataclass(frozen=True, slots=True, init=False)
class Gradient:
    """A blend of two or more colours: ``Gradient("white", "navy", angle=90)``.

    ``angle`` is in degrees; 0 runs left to right, 270 top to bottom. ``stops`` places
    each colour between 0 and 1.
    """

    colors: tuple[Color, ...]
    angle: float
    kind: Literal["linear", "radial"]
    stops: tuple[float, ...]
    opacity: float

    def __init__(
        self,
        *colors: ColorLike,
        angle: float = 270.0,
        kind: Literal["linear", "radial"] = "linear",
        stops: tuple[float, ...] = (),
        opacity: float = 1.0,
    ) -> None:
        if len(colors) < 2:
            raise ValueError("a gradient needs two or more colours")
        stops = tuple(stops) or tuple(i / (len(colors) - 1) for i in range(len(colors)))
        if len(stops) != len(colors):
            raise ValueError("give one stop for each colour")
        parsed = tuple(Color.parse(c) for c in colors)
        values = {"colors": parsed, "angle": angle, "kind": kind, "stops": stops, "opacity": opacity}
        for name, value in values.items():
            object.__setattr__(self, name, value)

    def to_record(self) -> Any:
        record = new("Gradient", field_1=int(self.kind == "radial"), field_3=self.opacity)
        for color, fraction in zip(self.colors, self.stops, strict=True):
            record.stops.add(color=color.to_record(), position=fraction, midpoint=0.5)
        record.field_4 = 0
        record.direction.angle = math.radians(self.angle)
        return record

    @classmethod
    def from_record(cls, record: Any) -> Gradient:
        angle = math.degrees(record.direction.angle)
        if record.HasField("line"):
            begin, end = record.line.start, record.line.end
            angle = math.degrees(math.atan2(begin.y - end.y, end.x - begin.x)) % 360
        return cls(
            *(Color.from_record(s.color) for s in record.stops),
            angle=round(angle, 3),
            kind="radial" if record.field_1 == 1 else "linear",
            stops=tuple(round(s.position, 6) for s in record.stops),
            opacity=record.field_3,
        )


ImageFit = Literal["original", "stretch", "tile", "fill", "fit"]
_FITS: tuple[ImageFit, ...] = ("original", "stretch", "tile", "fill", "fit")


@dataclass(frozen=True, slots=True)
class ImageFill:
    """An image as the fill of a cell, table, shape or sheet. ``tint`` lays a colour over it."""

    image: bytes | str | Path = field(repr=False)
    fit: ImageFit = "fill"
    tint: ColorLike | None = None
    name: str = "image.png"

    def __post_init__(self) -> None:
        if self.fit not in _FITS:
            raise ValueError(f"fit must be one of {', '.join(_FITS)}")
        if not isinstance(self.image, bytes):
            path = Path(self.image)
            object.__setattr__(self, "name", path.name)
            object.__setattr__(self, "image", path.read_bytes())
        if self.tint is not None:
            object.__setattr__(self, "tint", Color.parse(self.tint))


@dataclass(frozen=True, slots=True)
class NoFill:
    """An explicit "no fill", which hides the fill of the style below."""


NO_FILL = NoFill()
Fill = Color | Gradient | ImageFill | NoFill
FillLike = Fill | ColorLike


def parse_fill(value: FillLike) -> Fill:
    if isinstance(value, (Gradient, ImageFill, NoFill)):
        return value
    if isinstance(value, str) and value == "none":
        return NO_FILL
    return Color.parse(value)


def fill_to_record(fill: Fill, store: ObjectStore) -> Any:
    record = new("Fill")
    if isinstance(fill, Color):
        record.color.CopyFrom(fill.to_record())
    elif isinstance(fill, Gradient):
        record.gradient.CopyFrom(fill.to_record())
    elif isinstance(fill, ImageFill):
        from .media import image_size

        record.image.file.CopyFrom(store.add_data(fill.image, fill.name))  # type: ignore[arg-type]
        record.image.placement = _FITS.index(fill.fit)
        width, height = image_size(fill.image)  # type: ignore[arg-type]
        record.image.size.width, record.image.size.height = width, height
        if fill.tint is not None:
            record.image.tint.CopyFrom(fill.tint.to_record())  # type: ignore[union-attr]
    return record


def fill_from_record(record: Any, store: ObjectStore) -> Fill:
    if record.HasField("color"):
        return Color.from_record(record.color)
    if record.HasField("gradient"):
        return Gradient.from_record(record.gradient)
    if record.HasField("image"):
        image = record.image
        info = store.data_info(image.file)
        return ImageFill(
            store.data_bytes(image.file) or b"",
            _FITS[image.placement],
            Color.from_record(image.tint) if image.HasField("tint") else None,
            info.short_name if info else "",
        )
    return NO_FILL


Dash = Literal["solid", "dashed", "dotted", "none"]
_DASHES: dict[str, tuple[int, int, tuple[float, ...]]] = {
    # name: (line cap, pattern type, on/off lengths)
    "solid": (0, 1, ()),
    "dashed": (0, 0, (2.0, 2.0)),
    "dotted": (1, 0, (0.001, 2.0)),
    "none": (0, 2, ()),
}


@dataclass(frozen=True, slots=True)
class Stroke:
    """A line: cell border, shape outline, chart line.

    ``dash`` is a name or a tuple of on/off lengths in line widths. ``brush`` is a
    hand-drawn line such as ``"Chalk2"``; ``frame`` is a picture frame such as
    ``"Formal Shadow"``.
    """

    color: ColorLike = "black"
    width: float = 1.0
    dash: Dash | tuple[float, ...] = "solid"
    brush: str | None = None
    frame: str | None = None
    frame_scale: float = 1.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "color", Color.parse(self.color))
        if isinstance(self.dash, str) and self.dash not in _DASHES:
            raise ValueError(f"dash must be one of {', '.join(_DASHES)}, or a tuple of lengths")

    @classmethod
    def parse(cls, value: StrokeLike) -> Stroke:
        """Accept a Stroke, a colour, or ``"none"``."""
        if isinstance(value, Stroke):
            return value
        return NO_STROKE if value == "none" else cls(value)

    def to_record(self) -> Any:
        cap, kind, lengths = _DASHES[self.dash] if isinstance(self.dash, str) else (0, 0, self.dash)
        record = new(
            "Stroke",
            color=self.color.to_record(),  # type: ignore[union-attr]
            width=self.width,
            end_shape=cap,
            field_4=0,
            field_5=4.0,
            pattern={
                "kind": kind,
                "field_2": 0.0,
                "count": len(lengths),
                "lengths": [*lengths, *[0.0] * (6 - len(lengths))],
            },
        )
        if self.brush:
            record.brush.name = self.brush
        if self.frame:
            record.frame.name = self.frame
            record.frame.scale = self.frame_scale
        return record

    @classmethod
    def from_record(cls, record: Any) -> Stroke:
        pattern = record.pattern
        lengths = tuple(round(p, 3) for p in pattern.lengths[: pattern.count])
        if pattern.kind == 2:
            dash: Any = "none"
        elif pattern.kind == 1 or not lengths:
            dash = "solid"
        else:
            named = (n for n, (cap, _, known) in _DASHES.items() if known == lengths and cap == record.end_shape)
            dash = next(named, lengths)
        return cls(
            Color.from_record(record.color) if record.HasField("color") else "black",
            round(record.width, 4),
            dash,
            record.brush.name or None,
            record.frame.name or None,
            round(record.frame.scale, 4) if record.HasField("frame") else 1.0,
        )


NO_STROKE = Stroke("black", 0.0, "none")
StrokeLike = Stroke | ColorLike


@dataclass(frozen=True, slots=True)
class Shadow:
    """A shadow. ``angle`` is in degrees, ``offset`` and ``blur`` in points."""

    color: ColorLike = "black"
    angle: float = 315.0
    offset: float = 5.0
    blur: int = 5
    opacity: float = 0.75
    kind: Literal["drop", "contact", "curved"] = "drop"
    enabled: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "color", Color.parse(self.color))

    @classmethod
    def parse(cls, value: Shadow | str) -> Shadow:
        if isinstance(value, Shadow):
            return value
        if value == "none":
            return cls(enabled=False)
        raise ValueError("a shadow is a Shadow(...) or 'none'")

    def to_record(self) -> Any:
        kinds = ("drop", "contact", "curved")
        record = new(
            "Shadow",
            color=self.color.to_record(),  # type: ignore[union-attr]
            angle=self.angle,
            offset=self.offset,
            blur=self.blur,
            opacity=self.opacity,
            enabled=self.enabled,
            kind=kinds.index(self.kind),
        )
        if self.kind == "contact":
            record.field_9.field_2 = 0.2
        elif self.kind == "curved":
            record.field_10.field_1 = 0.6
        return record

    @classmethod
    def from_record(cls, record: Any) -> Shadow:
        return cls(
            Color.from_record(record.color) if record.HasField("color") else "black",
            round(stored(record, "angle", 315.0), 3),
            round(stored(record, "offset", 5.0), 3),
            stored(record, "blur", 1),
            round(stored(record, "opacity", 1.0), 4),
            ("drop", "contact", "curved")[record.kind],
            stored(record, "enabled", True),
        )


@dataclass(frozen=True, slots=True)
class Padding:
    """Space between content and edge, in points."""

    top: float = 0
    right: float = 0
    bottom: float = 0
    left: float = 0

    @classmethod
    def parse(cls, value: Padding | float) -> Padding:
        return value if isinstance(value, Padding) else cls(value, value, value, value)

    def to_record(self) -> Any:
        return new("Padding", left=self.left, top=self.top, right=self.right, bottom=self.bottom)

    @classmethod
    def from_record(cls, record: Any) -> Padding:
        return cls(record.top, record.right, record.bottom, record.left)
