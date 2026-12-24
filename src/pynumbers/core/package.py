"""Document package: the named files of a ``.numbers`` document.

A document is a zip file, or a folder that holds the same files (older documents
keep the ``Index`` part in a nested ``Index.zip``).
"""

from __future__ import annotations

import io
import os
import tempfile
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import BinaryIO

from ..errors import FormatError
from . import crypto

Source = str | os.PathLike[str] | bytes | BinaryIO


def read_package(source: Source, *, password: str | None = None) -> dict[str, bytes]:
    """Read every file of a document into memory."""
    files = _read_files(source)
    return crypto.decrypt(files, password) if crypto.VERIFIER in files else files


def _read_files(source: Source) -> dict[str, bytes]:
    if isinstance(source, bytes):
        return _read_zip(io.BytesIO(source))
    if hasattr(source, "read"):
        return _read_zip(source)  # type: ignore[arg-type]
    path = Path(source)  # type: ignore[arg-type]
    if not path.is_dir():
        return _read_zip(path)
    files = {p.relative_to(path).as_posix(): p.read_bytes() for p in path.rglob("*") if p.is_file()}
    nested = files.pop("Index.zip", None)
    if nested is not None:
        files.update(_read_zip(io.BytesIO(nested)))
    return files


def _read_zip(file: Path | BinaryIO) -> dict[str, bytes]:
    try:
        with zipfile.ZipFile(file) as record:
            return {n: record.read(n) for n in record.namelist() if not n.endswith("/")}
    except zipfile.BadZipFile as exc:
        raise FormatError("not a Numbers document") from exc


def write_package(
    target: str | os.PathLike[str] | BinaryIO,
    files: Mapping[str, bytes],
    *,
    password: str | None = None,
    hint: str = "",
) -> None:
    """Write a single-file document. A document on disk is replaced atomically."""
    if password:
        files = crypto.encrypt(files, password, hint)
    if hasattr(target, "write"):
        _write_zip(target, files)  # type: ignore[arg-type]
        return
    path = Path(target)  # type: ignore[arg-type]
    if path.is_dir():
        raise FormatError(f"{path} is a package folder; save to a new file name")
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "wb") as stream:
            _write_zip(stream, files)
        os.chmod(temporary, path.stat().st_mode & 0o777 if path.exists() else 0o644)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _write_zip(stream: BinaryIO, files: Mapping[str, bytes]) -> None:
    # The app stores entries uncompressed: the .iwa files are already Snappy-packed.
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_STORED) as record:
        for name, data in files.items():
            record.writestr(name, data)
