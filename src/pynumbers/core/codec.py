"""IWA codec: Snappy framing and record records.

An ``.iwa`` file is a sequence of frames ``00 <uint24 length> <raw snappy>``.
The decompressed stream is a sequence of records: a varint length, an
``Header`` and the payloads which that header describes.
"""

from __future__ import annotations

from collections.abc import Iterable

import cramjam

from ..errors import FormatError
from .schema import message_class

FRAME_SIZE = 65536
Header = message_class("Header")
_decompress = cramjam.snappy.decompress_raw
_compress = cramjam.snappy.compress_raw


def decompress(data: bytes) -> bytes:
    view, pos, out = memoryview(data), 0, []
    end = len(data)
    while pos < end:
        if view[pos] != 0 or pos + 4 > end:
            raise FormatError("damaged IWA frame")
        size = int.from_bytes(view[pos + 1 : pos + 4], "little")
        pos += 4
        try:
            out.append(bytes(_decompress(view[pos : pos + size])))
        except Exception as exc:
            raise FormatError("damaged IWA frame") from exc
        pos += size
    return out[0] if len(out) == 1 else b"".join(out)


def compress(data: bytes) -> bytes:
    view, out = memoryview(data), []
    for pos in range(0, len(data), FRAME_SIZE):
        frame = bytes(_compress(view[pos : pos + FRAME_SIZE]))
        out += (b"\x00", len(frame).to_bytes(3, "little"), frame)
    return b"".join(out)


def read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = buf[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, pos
        shift += 7


def write_varint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def split_records(stream: bytes) -> list[tuple[object, bytes]]:
    """Split a decompressed stream into ``(Header, payload bytes)`` pairs."""
    pos, end, records = 0, len(stream), []
    try:
        while pos < end:
            size, pos = read_varint(stream, pos)
            info = Header.FromString(stream[pos : pos + size])
            pos += size
            length = sum(m.length for m in info.parts)
            records.append((info, stream[pos : pos + length]))
            pos += length
    except Exception as exc:
        raise FormatError("damaged IWA record") from exc
    if pos != end:
        raise FormatError("truncated IWA record")
    return records


def join_records(records: Iterable[tuple[object, bytes]]) -> bytes:
    out: list[bytes] = []
    for info, payload in records:
        header = info.SerializeToString()
        out += (write_varint(len(header)), header, payload)
    return b"".join(out)
