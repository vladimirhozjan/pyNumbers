"""The record description of Numbers documents.

It is written in ``format/*.proto`` and stored as one serialized FileDescriptorSet
(see ``tools/build_format.py``), so there is no generated code. Message classes are built on first use.
"""

from __future__ import annotations

import json
from functools import cache
from importlib.resources import files
from typing import Any

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
from google.protobuf.message import Message

_DATA = files("pynumbers.core") / "data"


def _load_pool() -> descriptor_pool.DescriptorPool:
    pool = descriptor_pool.DescriptorPool()
    file_set = descriptor_pb2.FileDescriptorSet.FromString((_DATA / "format.binpb").read_bytes())
    for proto in file_set.file:
        pool.AddSerializedFile(proto.SerializeToString())
    return pool


_POOL = _load_pool()
TYPE_NAMES: dict[int, str] = {int(k): v for k, v in json.loads((_DATA / "types.json").read_text("utf-8")).items()}


def _preferred_ids() -> dict[str, int]:
    ids: dict[str, int] = {}
    for type_id, name in TYPE_NAMES.items():
        ids.setdefault(name, type_id)
    return ids


TYPE_IDS = _preferred_ids()


@cache
def message_class(name: str) -> type[Message]:
    """Return the message class for a name such as ``"Table"``."""
    return message_factory.GetMessageClass(_POOL.FindMessageTypeByName(f"numbers.{name}"))


@cache
def class_for_type(type_id: int) -> type[Message] | None:
    """Return the message class registered for a record type id, if it is known."""
    name = TYPE_NAMES.get(type_id)
    return message_class(name) if name else None


@cache
def token_kinds() -> dict[str, int]:
    """Return the numbers of the formula token kinds, by name."""
    return json.loads((_DATA / "tokens.json").read_text("utf-8"))


def new(name: str, /, **fields: Any) -> Any:
    """Create a message by name and set its fields."""
    return message_class(name)(**fields)


def stored(record: Message, field: str, otherwise: Any) -> Any:
    """Return the value of a field, or ``otherwise`` if the document leaves it out."""
    return getattr(record, field) if record.HasField(field) else otherwise
