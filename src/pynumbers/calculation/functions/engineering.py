"""Number bases and units of measure."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ...formats import Base
from .. import values as v
from ..values import CalcError, Shown
from .registry import Optional, number, scalar, text, whole

_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def _read(source: str, base: int) -> int:
    source = source.strip().lower()
    if base == 16:
        source = source.removeprefix("0x")
    allowed = _DIGITS[:base]
    if not 2 <= base <= 36 or any(char not in allowed for char in source.removeprefix("-")):
        raise CalcError(f"“{source}” is not a number in base {base}")
    return int(source, base) if source else 0


def _signed_hex(source: str) -> int:
    """Ten digits hold a number of 40 bits with a sign."""
    value = _read(source, 16)
    return value - (1 << 40) if value >= 1 << 39 else value


def _in_base(value: int, base: int, places: int, minus: bool = False) -> Any:
    return Shown(value, Base(base, places, minus)) if 2 <= base <= 36 else value


scalar("BASETONUM", text, whole)(_read)
scalar("NUMTOBASE", whole, whole, Optional(whole, 0))(lambda n, base, places: _in_base(n, base, places, True))

_BASES = {"BIN": 2, "OCT": 8, "HEX": 16}
for _name, _base in _BASES.items():
    _reader = _signed_hex if _name == "HEX" else (lambda source, base=_base: _read(source, base))
    scalar(f"{_name}2DEC", text, Optional(whole, 0))(lambda source, _places, read=_reader: read(source))
    scalar(f"DEC2{_name}", whole, Optional(whole, 0))(lambda n, places, base=_base: _in_base(n, base, places))
    for _other, _target in _BASES.items():
        if _other != _name:
            scalar(f"{_name}2{_other}", text, Optional(whole, 0))(
                lambda source, places, read=_reader, base=_target: _in_base(read(source), base, places)
            )

# -- units ------------------------------------------------------------------------------------------

_INCH, _LIGHT_YEAR = Decimal("0.0254"), Decimal(9460730472580800)
_PICA, _POINT = _INCH / 6, _INCH / 72
# Unit → how much of the basic unit it is. The numbers are those that the app uses.
_UNITS: dict[str, dict[str, Any]] = {
    "mass": {
        "g": 1, "sg": "14593.9", "lbm": "453.59237", "u": "1.6605390402E-24", "ozm": "28.349523125",
        "grain": "0.06479891", "cwt shweight": "45359.237", "uk_cwt lcwt hweight": "50802.34544",
        "stone": "6350.29318", "ton": "907184.74", "uk_ton LTON brton": "1016046.9088",
    },
    "distance": {
        "m": 1, "mi": "1609.344", "Nmi": 1852, "in": _INCH, "ft": "0.3048", "yd": "0.9144", "ang": "1E-10",
        "ell": "1.143", "ly": _LIGHT_YEAR, "parsec pc": "3.08567758128155E+16", "Picapt": _POINT, "Pica": _PICA,
        "survey_mi": "1609.3472186944",
    },
    "time": {"yr": 31556952, "day": 86400, "hr": 3600, "mn": 60, "sec": 1},
    "speed": {
        "m/s m/sec": 1, "m/h m/hr": Decimal(1) / 3600, "mph": "0.44704", "kn": Decimal(1852) / 3600,
        "admkn": "0.514773333333333333",
    },
    "pressure": {
        "Pa p": 1, "atm at": 101325, "mmHg": "133.322368421053", "psi": "6894.75729", "Torr": "133.322368421053",
    },
    "force": {"N": 1, "dyn dy": "1E-5", "lbf": "4.4482216152605", "pond": "0.00980665"},
    "energy": {
        "J": 1, "e": "1E-7", "c": "4.184", "cal": "4.1868", "eV ev": "1.602176634E-19", "HPh hh": 2684520,
        "Wh wh": 3600, "flb": "1.3558179483314", "BTU btu": "1055.05585257348",
    },
    "power": {"W w": 1, "HP h": "745.69987158227", "PS": "735.49875"},
    "magnetism": {"T": 1, "ga": "1E-4"},
    "volume": {
        "l L lt": 1, "tsp": "0.00492892159375", "tspm": "0.005", "tbs": "0.01478676478125", "oz": "0.0295735295625",
        "cup": "0.2365882365", "pt us_pt": "0.473176473", "uk_pt": "0.56826125", "qt": "0.946352946",
        "uk_qt": "1.13652", "gal": "3.785411784", "uk_gal": "4.54609", "barrel": "158.987294928",
        "bushel": "35.2391", "in3": "0.0163871", "ft3": "28.3168", "yd3": "764.554857984", "ang3": "1E-27",
        "m3": 1000, "mi3": Decimal("1609.344") ** 3 * 1000, "Nmi3": Decimal(1852) ** 3 * 1000,
        "ly3": _LIGHT_YEAR**3 * 1000, "Picapt3": _POINT**3 * 1000, "Pica3": "7.58662037037037E-5",
        "GRT regton": "2831.68", "MTON": "1132.672",
    },
    "area": {
        "m2": 1, "ha": 10000, "ar": 100, "Morgen": 2500, "uk_acre": "4046.8564224", "us_acre": "4046.87260987425",
        "ang2": "1E-20", "ft2": "0.092903", "in2": "0.00064516", "yd2": "0.83612736", "mi2": "2589988.110336",
        "Nmi2": 3429904, "ly2": _LIGHT_YEAR**2, "Picapt2": _POINT**2, "Pica2": _PICA**2,
    },
    "information": {"bit": 1, "byte": 8},
}  # fmt: skip
_PREFIXES = {
    "Y": 24, "Z": 21, "E": 18, "P": 15, "T": 12, "G": 9, "M": 6, "k": 3, "h": 2, "e": 1, "d": -1, "c": -2, "m": -3,
    "u": -6, "n": -9, "p": -12, "f": -15, "a": -18, "z": -21, "y": -24,
}  # fmt: skip
_BINARY = {"ki": 10, "Mi": 20, "Gi": 30, "Ti": 40, "Pi": 50, "Ei": 60, "Zi": 70, "Yi": 80}
# Units that take a prefix, as in "km", and the power that the prefix gets, as in "km2".
_PREFIXED = dict.fromkeys(
    [
        "g",
        "u",
        "m",
        "ang",
        "ly",
        "parsec",
        "pc",
        "sec",
        "m/s",
        "m/sec",
        "m/h",
        "m/hr",
        "Pa",
        "p",
        "atm",
        "at",
        "mmHg",
        "N",
        "dyn",
        "dy",
        "pond",
        "J",
        "e",
        "c",
        "cal",
        "eV",
        "ev",
        "Wh",
        "wh",
        "W",
        "w",
        "T",
        "ga",
        "l",
        "L",
        "lt",
        "bit",
        "byte",
    ],
    1,
) | {"m2": 2, "m3": 3, "ang2": 2, "ang3": 3}
_FACTORS = {
    name: (kind, Decimal(size))
    for kind, units in _UNITS.items()
    for names, size in units.items()
    for name in names.split()
}
# Temperatures: name → (size of a degree in kelvins, kelvins at zero).
_TEMPERATURES = {
    **dict.fromkeys(("C", "cel"), (Decimal(1), Decimal("273.15"))),
    **dict.fromkeys(("K", "kel"), (Decimal(1), Decimal(0))),
    **dict.fromkeys(("F", "fah"), (Decimal(5) / 9, Decimal("459.67") * 5 / 9)),
    "Rank": (Decimal(5) / 9, Decimal(0)),
    "Reau": (Decimal("1.25"), Decimal("273.15")),
}


def _unit(name: str) -> tuple[str, Decimal, Decimal]:
    """Return what a unit measures, its size and where its zero is."""
    if name in _TEMPERATURES:
        return "temperature", *_TEMPERATURES[name]
    if name in _FACTORS:
        return *_FACTORS[name], Decimal(0)
    rest = name[2:]
    if name[:2] in _BINARY and rest in ("bit", "byte"):
        return "information", _FACTORS[rest][1] * 2 ** _BINARY[name[:2]], Decimal(0)
    rest = name[1:]
    if name[:1] in _PREFIXES and rest in _PREFIXED:
        kind, size = _FACTORS[rest]
        return kind, size.scaleb(_PREFIXES[name[0]] * _PREFIXED[rest]), Decimal(0)
    raise CalcError(f"there is no unit “{name}”")


@scalar("CONVERT", number, text, text)
def convert(value: Any, source: str, target: str) -> Any:
    kind, size, zero = _unit(source)
    other, target_size, target_zero = _unit(target)
    if kind != other:
        raise CalcError("these units measure different things")
    return (v.exact(value) * size + zero - target_zero) / target_size
