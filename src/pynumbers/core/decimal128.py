"""Numbers stores numeric values as IEEE 754 decimal128 (binary integer coding)."""

from __future__ import annotations

from decimal import Context, Decimal

BIAS = 6176
_COEFFICIENT = (1 << 113) - 1
_MAX_DIGITS = 34
_ROUNDING = Context(prec=_MAX_DIGITS)
_POWERS = [10**n for n in range(40)]
Number = int | float | Decimal


_LARGEST_INT = 1 << 63


def unpack(raw: bytes) -> int | float:
    """Decode to ``int`` when the value is whole, else to the nearest ``float``."""
    bits = int.from_bytes(raw, "little")
    coefficient = bits & _COEFFICIENT
    exponent = (bits >> 113 & 0x3FFF) - BIAS
    if bits >> 127:
        coefficient = -coefficient
    if exponent == 0:
        return coefficient
    if exponent > 0:
        whole = coefficient * 10**exponent
        return whole if abs(whole) < _LARGEST_INT else float(whole)
    power = _POWERS[-exponent] if exponent > -40 else 10**-exponent
    # Integer division in Python rounds correctly, so this is the nearest float.
    value = coefficient / power
    return coefficient // power if value.is_integer() and coefficient % power == 0 else value


def unpack_exact(raw: bytes) -> Decimal:
    bits = int.from_bytes(raw, "little")
    digits = tuple(map(int, str(bits & _COEFFICIENT)))
    return Decimal((bits >> 127, digits, (bits >> 113 & 0x3FFF) - BIAS))


def pack(value: Number) -> bytes:
    if type(value) is int and -(10**_MAX_DIGITS) < value < 10**_MAX_DIGITS:
        sign, coefficient, exponent = value < 0, abs(value), 0
    else:
        number = value if isinstance(value, Decimal) else Decimal(repr(value) if type(value) is float else int(value))
        if not number.is_finite():
            raise ValueError(f"a cell cannot hold {value!r}")
        sign, digits, exponent = number.as_tuple()
        if len(digits) > _MAX_DIGITS:
            number = _ROUNDING.plus(number)
            sign, digits, exponent = number.as_tuple()
        coefficient = int("".join(map(str, digits)))
        while exponent < 0 and coefficient and coefficient % 10 == 0:
            coefficient //= 10
            exponent += 1
        if not -BIAS <= exponent < 0x3FFF - BIAS:
            raise ValueError(f"number out of range: {value!r}")
    return (sign << 127 | (exponent + BIAS) << 113 | coefficient).to_bytes(16, "little")


def split(value: Number) -> tuple[int, int]:
    """Return the (low, high) 64-bit words used by number nodes in formulas."""
    raw = pack(value)
    return int.from_bytes(raw[:8], "little"), int.from_bytes(raw[8:], "little")
