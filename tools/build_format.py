"""Write the data files of the library from their sources in ``format/``.

- ``format/*.proto`` describe the records of a document. They become ``core/data/format.binpb``.
- ``format/blank.json`` holds the document that every new document starts from. It becomes ``data/blank.numbers``.

Usage: ``python tools/build_format.py``. It needs ``pip install grpcio-tools``.
``python tools/build_format.py --read`` writes ``blank.json`` from ``blank.numbers`` instead.
"""

import base64
import json
import plistlib
import sys
from io import BytesIO
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from google.protobuf import json_format

ROOT = Path(__file__).parents[1]
SOURCES, PACKAGE = ROOT / "format", ROOT / "src/pynumbers"
BLANK, TEXT = PACKAGE / "data/blank.numbers", SOURCES / "blank.json"


def build_description() -> None:
    from grpc_tools import protoc

    names = sorted(path.name for path in SOURCES.glob("*.proto"))
    target = PACKAGE / "core/data/format.binpb"
    if protoc.main(["protoc", f"-I{SOURCES}", "--include_imports", f"-o{target}", *names]):
        raise SystemExit("the description has a mistake")


def as_dict(message: Any) -> dict[str, Any]:
    return json_format.MessageToDict(message, preserving_proto_field_name=True)


def read_blank() -> None:
    from pynumbers.core import codec
    from pynumbers.core.schema import class_for_type

    found: dict[str, Any] = {}
    with ZipFile(BLANK) as package:
        for name in package.namelist():
            content = package.read(name)
            if name.endswith(".iwa"):
                records = []
                for header, payload in codec.split_records(codec.decompress(content)):
                    (part,) = header.parts
                    kind = class_for_type(part.type)
                    assert kind is not None
                    part.ClearField("length")
                    records.append({"header": as_dict(header), "content": as_dict(kind.FromString(payload))})
                found[name] = records
            elif name.endswith(".plist"):
                found[name] = plistlib.loads(content)
            elif name.endswith(".png"):
                found[name] = base64.b64encode(content).decode()
            else:
                found[name] = content.decode()
    lines = []
    for name, content in found.items():
        if name.endswith(".iwa"):
            rows = ",\n".join(json.dumps(record, ensure_ascii=False) for record in content)
            lines.append(f"{json.dumps(name)}: [\n{rows}\n]")
        else:
            lines.append(f"{json.dumps(name)}: {json.dumps(content)}")
    # The largest number, rounded up as it is written, would be too large to read.
    text = ",\n".join(lines).replace("3.4028235e+38", "3.4028234e+38")
    TEXT.write_text("{\n" + text + "\n}\n", "utf-8")


def build_blank() -> None:
    from pynumbers.core import codec
    from pynumbers.core.package import write_package
    from pynumbers.core.schema import class_for_type

    files = {}
    for name, content in json.loads(TEXT.read_text("utf-8")).items():
        if name.endswith(".iwa"):
            records = []
            for record in content:
                header = json_format.ParseDict(record["header"], codec.Header())
                (part,) = header.parts
                kind = class_for_type(part.type)
                assert kind is not None
                payload = json_format.ParseDict(record["content"], kind()).SerializeToString()
                part.length = len(payload)
                records.append((header, payload))
            files[name] = codec.compress(codec.join_records(records))
        elif name.endswith(".plist"):
            files[name] = plistlib.dumps(content, fmt=plistlib.FMT_BINARY)
        else:
            files[name] = base64.b64decode(content) if name.endswith(".png") else content.encode()
    stream = BytesIO()
    write_package(stream, files)
    BLANK.write_bytes(stream.getvalue())


if __name__ == "__main__":
    if "--read" in sys.argv:
        read_blank()
    else:
        build_description()
        build_blank()
