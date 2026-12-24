import struct
import zlib
from io import BytesIO
from pathlib import Path

import pytest

import pynumbers as pn

TEMPLATES = sorted(Path("/Applications").glob("Numbers*.app/Contents/SharedSupport/Templates/*/*.nmbtemplate"))


def pytest_addoption(parser):
    parser.addoption("--app", action="store_true", help="also open documents in the real Numbers app")


def pytest_collection_modifyitems(config, items):
    if not config.getoption("--app"):
        skip = pytest.mark.skip(reason="needs --app")
        for item in items:
            if "app" in item.keywords:
                item.add_marker(skip)


def reopen(doc: pn.Document) -> pn.Document:
    return pn.Document(BytesIO(doc.to_bytes()))


@pytest.fixture
def doc():
    return pn.Document()


@pytest.fixture
def sheet(doc):
    return doc.sheets[0]


@pytest.fixture
def table(sheet):
    rows = [["Item", "Price", "Count"], ["Paper", 12.5, 4], ["Ink", 30, 2], ["Pen", 1.5, 10]]
    return sheet.tables.add("Costs", rows)


@pytest.fixture
def again(doc):
    """Save and read the document, and return its first sheet."""
    return lambda: reopen(doc).sheets[0]


def png(width: int = 8, height: int = 6) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    rows = b"".join(b"\0" + b"\xc8\x3c\x28" * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
