"""Documents with a password.

The key comes from the password with PBKDF2 (HMAC-SHA1). Each file is AES-128-CBC: a random
vector, then a random block and the content, then an HMAC-SHA1 of the content. ``.iwpv2``
holds the salt and a check value, ``.iwph`` the hint.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import struct
from collections.abc import Mapping
from typing import Any

from ..errors import FormatError, PasswordError, UnsupportedError

VERIFIER = ".iwpv2"
HINT = ".iwph"
# Files that stay readable, so that the system can tell what the document is.
_PLAIN = frozenset({VERIFIER, HINT, "Metadata/Properties.plist", "Metadata/DocumentIdentifier"})
_BLOCK, _MAC = 16, 20
_ROUNDS = 100_000


def decrypt(files: Mapping[str, bytes], password: str | None) -> dict[str, bytes]:
    """Return the files of a protected document as plain files."""
    verifier = files[VERIFIER]
    version, kind, rounds = struct.unpack_from("<HHI", verifier)
    if (version, kind) != (2, 1) or len(verifier) != 104:
        raise UnsupportedError(f"unknown kind of password protection ({version}, {kind})")
    if password is None:
        hint = files.get(HINT, b"").decode("utf-8", "replace")
        raise PasswordError("the document needs a password" + (f"; the hint is {hint!r}" if hint else ""))
    salt, vector, check = verifier[8:24], verifier[24:40], verifier[40:]
    key = _key(password, salt, rounds)
    check = _cipher(key, vector, encrypt=False, data=check)
    if hashlib.sha256(check[:32]).digest() != check[32:]:
        raise PasswordError("wrong password")
    secret = password.encode()
    return {
        name: data if name in _PLAIN else _decrypt_file(name, data, key, secret)
        for name, data in files.items()
        if name not in (VERIFIER, HINT)
    }


def encrypt(files: Mapping[str, bytes], password: str, hint: str = "") -> dict[str, bytes]:
    salt, vector, sample = os.urandom(16), os.urandom(_BLOCK), os.urandom(32)
    key, secret = _key(password, salt, _ROUNDS), password.encode()
    check = _cipher(key, vector, encrypt=True, data=sample + hashlib.sha256(sample).digest())
    result = {name: data if name in _PLAIN else _encrypt_file(data, key, secret) for name, data in files.items()}
    result[VERIFIER] = struct.pack("<HHI", 2, 1, _ROUNDS) + salt + vector + check
    if hint:
        result[HINT] = hint.encode()
    return result


def _key(password: str, salt: bytes, rounds: int) -> bytes:
    return hashlib.pbkdf2_hmac("sha1", password.encode(), salt, rounds, 16)


def _decrypt_file(name: str, data: bytes, key: bytes, secret: bytes) -> bytes:
    if len(data) < 3 * _BLOCK + _MAC or (len(data) - _MAC) % _BLOCK:
        raise FormatError(f"{name} is damaged")
    content = _cipher(key, data[:_BLOCK], encrypt=False, data=data[_BLOCK:-_MAC])
    content = content[_BLOCK : -content[-1]]
    if not hmac.compare_digest(hmac.digest(secret, content, "sha1"), data[-_MAC:]):
        raise FormatError(f"{name} is damaged")
    return content


def _encrypt_file(content: bytes, key: bytes, secret: bytes) -> bytes:
    vector = os.urandom(_BLOCK)
    fill = _BLOCK - len(content) % _BLOCK
    padded = b"".join((os.urandom(_BLOCK), content, bytes([fill]) * fill))
    return vector + _cipher(key, vector, encrypt=True, data=padded) + hmac.digest(secret, content, "sha1")


def _cipher(key: bytes, vector: bytes, *, encrypt: bool, data: bytes) -> bytes:
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError as error:
        raise UnsupportedError("passwords need the 'cryptography' package: pip install pynumbers[crypto]") from error
    cipher: Any = Cipher(algorithms.AES(key), modes.CBC(vector))
    step = cipher.encryptor() if encrypt else cipher.decryptor()
    return step.update(data) + step.finalize()
