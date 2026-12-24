"""Facts about embedded files."""

from __future__ import annotations

import re
import struct


def image_size(data: bytes) -> tuple[float, float]:
    """Return the natural size of a picture in points. An unknown format gives 100 × 100."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return tuple(map(float, struct.unpack_from(">II", data, 16)))  # type: ignore[return-value]
    if data[:3] == b"GIF":
        return tuple(map(float, struct.unpack_from("<HH", data, 6)))  # type: ignore[return-value]
    if data[:2] == b"\xff\xd8":
        return _jpeg_size(data)
    if data[:2] in (b"II", b"MM"):
        return _tiff_size(data)
    if data[:4] == b"%PDF":
        box = re.search(rb"/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", data)
        if box:
            left, bottom, right, top = map(float, box.groups())
            return right - left, top - bottom
    if data[4:8] == b"ftyp":
        box = re.search(rb"ispe\0\0\0\0(.{8})", data, re.DOTALL)
        if box:
            return tuple(map(float, struct.unpack(">II", box[1])))  # type: ignore[return-value]
    return 100.0, 100.0


def _jpeg_size(data: bytes) -> tuple[float, float]:
    at = 2
    while at + 9 < len(data):
        marker, length = data[at + 1], int.from_bytes(data[at + 2 : at + 4])
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack_from(">HH", data, at + 5)
            return float(width), float(height)
        at += 2 + length
    return 100.0, 100.0


def _tiff_size(data: bytes) -> tuple[float, float]:
    order = "<" if data[:2] == b"II" else ">"
    (at,) = struct.unpack_from(order + "I", data, 4)
    (count,) = struct.unpack_from(order + "H", data, at)
    size = {256: 100.0, 257: 100.0}
    for i in range(count):
        tag, kind = struct.unpack_from(order + "HH", data, at + 2 + 12 * i)
        if tag in size:
            size[tag] = float(struct.unpack_from(order + ("H" if kind == 3 else "I"), data, at + 10 + 12 * i)[0])
    return size[256], size[257]


def media_duration(data: bytes) -> float:
    """Return the length of a sound or movie in seconds, or 0 if the format is unknown."""
    if data[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free"):
        at = data.find(b"mvhd")
        if at < 0:
            return 0.0
        version = data[at + 4]
        scale, length = struct.unpack_from(">IQ" if version else ">II", data, at + (24 if version else 16))
        return length / scale if scale else 0.0
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        rate = struct.unpack_from("<I", data, 28)[0]
        at = data.find(b"data")
        return struct.unpack_from("<I", data, at + 4)[0] / rate if at > 0 and rate else 0.0
    return _mp3_duration(data)


_MP3_RATES = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)


def _mp3_duration(data: bytes) -> float:
    start = 0
    if data[:3] == b"ID3":
        start = 10 + sum((byte & 127) << shift for byte, shift in zip(data[6:10], (21, 14, 7, 0), strict=True))
    head = data[start : start + 4]
    if len(head) < 4 or head[0] != 0xFF or head[1] & 0xE0 != 0xE0:
        return 0.0
    index = head[2] >> 4
    return (len(data) - start) * 8 / (_MP3_RATES[index] * 1000) if 0 < index < 15 else 0.0


def movie_size(data: bytes) -> tuple[float, float]:
    """Return the picture size of an MP4 or QuickTime movie, or 640 × 360."""
    for match in re.finditer(b"tkhd", data):
        at = match.start()
        end = at - 4 + struct.unpack_from(">I", data, at - 4)[0]
        width, height = struct.unpack_from(">II", data, end - 8)
        if width and height:
            return width / 65536, height / 65536
    return 640.0, 360.0
