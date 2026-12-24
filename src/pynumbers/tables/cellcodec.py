"""Binary form of one table cell (storage version 5).

A cell is a 12-byte head, then the fields whose bit is set in the flags. Few
distinct flag combinations occur in a document, so each gets one precompiled
``struct.Struct``. That makes both directions a single C call per cell.
"""

from __future__ import annotations

import struct
from functools import cache

from ..core import decimal128

VERSION = 5

EMPTY, NUMBER, TEXT, DATE, BOOLEAN, DURATION, ERROR, RICH_TEXT, CURRENCY = 0, 2, 3, 5, 6, 7, 8, 9, 10

# (flag, struct code, attribute), in storage order.
_FIELDS = (
    (0x1, "16s", "decimal"),
    (0x2, "d", "double"),
    (0x4, "d", "seconds"),
    (0x8, "I", "string"),
    (0x10, "I", "rich_text"),
    (0x20, "I", "cell_style"),
    (0x40, "I", "text_style"),
    (0x80, "I", "highlighting"),
    (0x100, "I", "highlighting_rule"),
    (0x200, "I", "formula"),
    (0x400, "I", "control"),
    (0x800, "I", "formula_error"),
    (0x1000, "I", "format_kind"),
    (0x2000, "I", "number_format"),
    (0x4000, "I", "currency_format"),
    (0x8000, "I", "date_format"),
    (0x10000, "I", "duration_format"),
    (0x20000, "I", "text_format"),
    (0x40000, "I", "boolean_format"),
    (0x80000, "I", "comment"),
    (0x100000, "I", "import_warning"),
)
_KNOWN = (1 << 21) - 1
_HEAD = struct.Struct("<BB4sHI")
FIELD_NAMES = tuple(name for _, _, name in _FIELDS)
VALUE_FIELDS = ("decimal", "double", "seconds", "string", "rich_text")

# Which format slot shows each kind, and the value of ``format_kind`` for it.
FORMAT_SLOTS = {
    "number_format": 1,
    "currency_format": 2,
    "date_format": 3,
    "duration_format": 4,
    "text_format": 5,
    "boolean_format": 6,
}
# Marks a format that the user chose, as opposed to one the app derived from the value.
EXPLICIT_FORMAT = {
    "number_format": 0x1,
    "currency_format": 0x802,
    "duration_format": 0x4,
    "date_format": 0x8,
    "boolean_format": 0x20,
    "text_format": 0x80,
}


@cache
def _layout(flags: int) -> tuple[struct.Struct, tuple[str, ...]]:
    used = [(code, name) for bit, code, name in _FIELDS if flags & bit]
    return struct.Struct("<12x" + "".join(c for c, _ in used)), tuple(n for _, n in used)


@cache
def _packer(flags: int) -> tuple[struct.Struct, tuple[str, ...]]:
    used = [(code, name) for bit, code, name in _FIELDS if flags & bit]
    return struct.Struct("<BB4sHI" + "".join(c for c, _ in used)), tuple(n for _, n in used)


class CellData:
    """Decoded fields of a cell. ``None`` means that the field is absent."""

    __slots__ = ("explicit", "kind", "reserved", "tail", *FIELD_NAMES)

    def __init__(self, kind: int = EMPTY) -> None:
        self.kind = kind
        self.reserved = b"\0\0\0\0"
        self.explicit = 0
        self.tail = b""
        for name in FIELD_NAMES:
            setattr(self, name, None)

    @classmethod
    def unpack(cls, raw: bytes) -> CellData:
        cell = cls()
        _, cell.kind, cell.reserved, cell.explicit, flags = _HEAD.unpack_from(raw)
        layout, names = _layout(flags & _KNOWN)
        for name, value in zip(names, layout.unpack_from(raw), strict=True):
            setattr(cell, name, value)
        cell.tail = raw[layout.size :] if flags & ~_KNOWN else b""
        return cell

    def pack(self) -> bytes:
        flags = 0
        for bit, _, name in _FIELDS:
            if getattr(self, name) is not None:
                flags |= bit
        packer, names = _packer(flags)
        head = VERSION, self.kind, self.reserved, self.explicit, flags
        return packer.pack(*head, *[getattr(self, name) for name in names])

    @property
    def is_blank(self) -> bool:
        return self.kind == EMPTY and all(getattr(self, name) is None for name in FIELD_NAMES)

    def copy(self) -> CellData:
        clone = CellData(self.kind)
        for name in CellData.__slots__:
            setattr(clone, name, getattr(self, name))
        return clone


def raw_kind(raw: bytes) -> int:
    return raw[1]


def raw_flags(raw: bytes) -> int:
    return int.from_bytes(raw[8:12], "little")


def raw_field(raw: bytes, flag: int) -> int | None:
    """Read one 32-bit field from a packed cell without decoding the rest."""
    flags = raw_flags(raw)
    if not flags & flag:
        return None
    below = flags & (flag - 1)
    offset = 12 + 4 * (below & ~7).bit_count() + 16 * (below & 1) + 8 * (below >> 1 & 3).bit_count()
    return int.from_bytes(raw[offset : offset + 4], "little")


def raw_number(raw: bytes) -> int | float:
    return decimal128.unpack(raw[12:28])


def raw_double(raw: bytes) -> float:
    return struct.unpack_from("<d", raw, 12)[0]
