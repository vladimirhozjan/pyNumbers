"""What a value looks like in a cell with a given format, as text.

The rules were measured in the app with ``=A1&""``; ``tests/data/shown.json`` holds the cases.
Marks, names and symbols are those of the current locale (:mod:`pynumbers.core.locales`).
"""

from __future__ import annotations

import datetime as dt
import re
from decimal import ROUND_HALF_UP, Context, Decimal
from fractions import Fraction as Ratio
from typing import Any

from .core.locales import current
from .formats import (
    Base,
    Currency,
    CustomDate,
    CustomNumber,
    CustomText,
    Date,
    Duration,
    Format,
    Fraction,
    Number,
    Percentage,
    Rating,
    Scientific,
)

_ENGLISH_MARKS = [".", ",", "-", "0", "%"]
# The app shows and compares numbers with this many digits.
FIFTEEN_DIGITS = Context(prec=15, rounding=ROUND_HALF_UP)
_WIDE = Context(prec=400, rounding=ROUND_HALF_UP)
_SYMBOLS = {
    "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "INR": "₹", "KRW": "₩", "CNY": "CN¥", "BRL": "R$", "CAD": "CA$",
    "AUD": "A$", "NZD": "NZ$", "MXN": "MX$", "HKD": "HK$", "TWD": "NT$", "ILS": "₪", "VND": "₫", "PHP": "₱",
}  # fmt: skip
# Length in seconds, longest first.
_UNITS = {
    "weeks": 604800, "days": 86400, "hours": 3600, "minutes": 60, "seconds": 1, "milliseconds": Decimal("0.001"),
}  # fmt: skip
CURRENCIES = tuple(_SYMBOLS)
UNIT_NAMES = tuple(_UNITS)
_AMOUNT = re.compile(r"[#0,]+(?:\.0+)?")
_DATE_TOKEN = re.compile(r"'((?:[^']|'')*)'|([A-Za-z])\2*|[^A-Za-z']+")
_PLACEHOLDER = re.compile(r"'([^']*)'|([#0,]*[#0](?:\.[#0]+)?|\.[#0]+)|([^'#0]+)|(.)")


def show(value: Any, form: Format | None = None) -> str:
    """Return the text that the app shows for a value."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return current().words[0 if value else 1]
    if isinstance(value, str):
        return form.pattern.replace("{}", value) if isinstance(form, CustomText) else value
    if isinstance(value, dt.timedelta):
        return show_duration(value, form if isinstance(form, Duration) else Duration())
    if isinstance(value, dt.date):
        return show_date(value, form.pattern if isinstance(form, (Date, CustomDate)) else "yyyy-MM-dd")
    if isinstance(value, (int, float, Decimal)):
        return show_number(decimal(value), form)
    return str(value)


def decimal(value: float | Decimal) -> Decimal:
    """The number as the app keeps it: a typed ``0.1`` is exactly 0.1."""
    if isinstance(value, Decimal):
        return value
    return Decimal(repr(value)) if type(value) is float else Decimal(value)


# -- numbers ---------------------------------------------------------------------------


def plain(value: Decimal) -> str:
    """All digits that matter, without an exponent."""
    text = f"{FIFTEEN_DIGITS.plus(value):f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def spelled(text: str) -> str:
    """Change the signs in the digits of a number to those of the locale."""
    locale = current()
    if locale.marks == _ENGLISH_MARKS:
        return text
    marks = dict(zip(".,-", locale.marks, strict=False))
    return "".join(marks.get(char, char) for char in locale.digits(text))


def symbol_of(code: str) -> str:
    """Return the sign of a currency; its code if it has none."""
    return current().symbols.get(code) or _SYMBOLS.get(code, code)


def _digits(value: Decimal, places: int | None, thousands: bool) -> str:
    """The digits of a number without its sign."""
    if places is None:
        text = plain(value.copy_abs())
    else:
        text = f"{value.copy_abs().quantize(Decimal(1).scaleb(-places), context=_WIDE):f}"
    if not thousands:
        return text
    whole, point, rest = text.partition(".")
    return f"{int(whole):,}{point}{rest}"


def _signed(text: str, value: Decimal, negative: str) -> str:
    if value >= 0 or negative == "red":
        return text
    return f"{current().minus}{text}" if negative == "minus" else f"({text})"


def _amount(value: Decimal, form: Currency) -> str:
    """An amount of money without its sign, with the symbol where the locale has it."""
    _, pattern, _, least, below, _ = current().money
    if value < 0 and form.negative == "minus":
        # Most languages have no sign in this pattern: it stands in front.
        pattern = below.replace("-", current().minus) if "-" in below else current().minus + below
    digits = _digits(value, form.decimals, form.thousands)
    if len(digits.partition(".")[0].replace(",", "")) < 3 + int(least):
        digits = digits.replace(",", "")
    before, after = _AMOUNT.split(pattern)
    symbol = symbol_of(form.code)
    if before.endswith("¤") and symbol[-1:].isalpha():
        symbol += "\u00a0"
    return before.replace("¤", symbol) + spelled(digits) + after.replace("¤", symbol)


def show_number(value: Decimal, form: Format | None) -> str:
    match form:
        case Number():
            return _signed(spelled(_digits(value, form.decimals, form.thousands)), value, form.negative)
        case Currency():
            if form.accounting:
                digits = spelled(_digits(value, form.decimals, form.thousands))
                return f"{symbol_of(form.code)}\u200e\t{_signed(digits, value, 'parentheses')}"
            amount = _amount(value, form)
            return f"({amount})" if value < 0 and form.negative.endswith("arentheses") else amount
        case Percentage():
            digits = spelled(_digits(value.scaleb(2), form.decimals, form.thousands))
            share = _AMOUNT.sub(lambda _: digits, current().share).replace("%", current().marks[4])
            return _signed(share, value, form.negative)
        case Scientific():
            return spelled(_scientific(value, form.decimals))
        case Fraction():
            return spelled(_fraction(value, form))
        case Base():
            return in_base(_whole(value), form)
        case Rating():
            return spelled(plain(value)) + " ★"
        case CustomNumber():
            return _custom_number(value, form)
    return spelled(plain(value))


def _scientific(value: Decimal, places: int | None) -> str:
    power = value.adjusted() if value else 0
    mantissa = _digits(value.scaleb(-power), places, False)
    if mantissa.startswith("10"):
        power += 1
        mantissa = _digits(value.scaleb(-power), places, False)
    return f"{'-' if value < 0 else ''}{mantissa}E{power:+03d}"


def _whole(value: Decimal) -> int:
    return int(value.to_integral_value(ROUND_HALF_UP))


def _fraction(value: Decimal, form: Fraction) -> str:
    whole, part = divmod(Ratio(value.copy_abs()), 1)
    if form.denominator:
        top, bottom = _whole(Decimal(part.numerator * form.denominator) / part.denominator), form.denominator
    else:
        nearest = part.limit_denominator(10**form.digits - 1)
        top, bottom = nearest.numerator, nearest.denominator
    if top == bottom:
        whole, top = whole + 1, 0
    pieces = [str(whole)] if whole or not top else []
    if top:
        pieces.append(f"{top}/{bottom}")
    return ("-" if value < 0 and (whole or top) else "") + " ".join(pieces)


def in_base(number: int, form: Base) -> str:
    """Write a whole number in a base from 2 to 36."""
    if form.base < 2:
        return str(number)
    sign = ""
    if number < 0:
        if form.minus_sign:
            sign, number = "-", -number
        else:
            number &= 0xFFFFFFFF
    digits = ""
    while number or not digits:
        number, last = divmod(number, form.base)
        digits = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"[last] + digits
    return sign + digits.rjust(form.places, "0")


def _custom_number(value: Decimal, form: CustomNumber) -> str:
    pattern, is_rule = form.pattern, False
    for sign, limit, other in form.rules:
        bound = decimal(limit)
        holds = {
            "=": value == bound,
            "<": value < bound,
            "<=": value <= bound,
            ">": value > bound,
            ">=": value >= bound,
        }
        if holds[sign]:
            pattern, is_rule = other, True
            break
    scaled = value if is_rule else value * decimal(form.scale)
    pieces, has_digits = [], False
    for quoted, digits, other, rest in _PLACEHOLDER.findall(pattern):
        if digits and not has_digits:
            has_digits = True
            pieces.append(_by_pattern(scaled.scaleb(2) if "%" in pattern else scaled, digits))
        else:
            symbol = symbol_of(form.currency) if form.currency else "¤"
            pieces.append(quoted or other.replace("¤", symbol) or rest)
    # A rule for negative numbers says itself how it shows them.
    sign = current().minus if value < 0 and has_digits and not is_rule else ""
    return sign + "".join(pieces)


def _by_pattern(value: Decimal, pattern: str) -> str:
    whole, _, places = pattern.partition(".")
    text = _digits(value, len(places), "," in whole)
    left, _, right = text.partition(".")
    least = len(places.rstrip("#"))
    while len(right) > least and right.endswith("0"):
        right = right[:-1]
    left = left.rjust(whole.count("0"), "0")
    return spelled(f"{left}.{right}" if right else left)


# -- dates -----------------------------------------------------------------------------


def week_of_year(day: dt.date, first: int = 6) -> int:
    """Number of the week in the year, for weeks that start on ``first`` (Monday is 0)."""
    start = dt.date(day.year, 1, 1)
    return (day.timetuple().tm_yday + (start.weekday() - first) % 7 - 1) // 7 + 1


def _date_part(moment: dt.datetime, letter: str, width: int) -> str:
    day, locale = moment.date(), current()

    def named(whole: list[str], short: list[str], index: int) -> str:
        return short[index] if width <= 3 else whole[index][:1] if width == 5 else whole[index]

    if letter in "yYu":
        return f"{moment.year % 100:02d}" if width == 2 else str(moment.year).rjust(width, "0")
    if letter in "ML":
        names = locale.months[letter == "L"], locale.months[2]
        return named(*names, moment.month - 1) if width > 2 else str(moment.month).rjust(width, "0")
    if letter == "E" or (letter in "ec" and width > 2):
        return named(*locale.days, day.isoweekday() % 7)
    if letter == "a":
        return locale.halves[moment.hour >= 12]
    if letter == "G":
        return "AD"
    quarter = (moment.month + 2) // 3
    if letter in "Qq" and width > 2:
        ending = ("st", "nd", "rd", "th")[quarter - 1]
        return f"Q{quarter}" if width == 3 else f"{quarter}{ending} quarter"
    if letter == "S":
        return f"{moment.microsecond:06d}"[:width].ljust(width, "0")
    first_of_month = day.replace(day=1)
    numbers = {
        "d": day.day,
        "D": day.timetuple().tm_yday,
        "H": moment.hour,
        "k": moment.hour or 24,
        "h": moment.hour % 12 or 12,
        "K": moment.hour % 12,
        "m": moment.minute,
        "s": moment.second,
        "Q": quarter,
        "q": quarter,
        "e": day.isoweekday() % 7 + 1,
        "c": day.isoweekday() % 7 + 1,
        "F": (day.day - 1) // 7 + 1,
        "w": week_of_year(day),
        "W": (day.day + first_of_month.isoweekday() % 7 - 1) // 7 + 1,
    }
    return str(numbers[letter]).rjust(width, "0") if letter in numbers else letter * width


def show_date(value: dt.date, pattern: str) -> str:
    moment = value if isinstance(value, dt.datetime) else dt.datetime(value.year, value.month, value.day)
    pieces = []
    for token in _DATE_TOKEN.finditer(pattern):
        if token[2]:
            pieces.append(current().digits(_date_part(moment, token[2], len(token[0]))))
        else:
            pieces.append(token[0] if token[1] is None else token[1].replace("''", "'") or "'")
    return "".join(pieces)


# -- durations -------------------------------------------------------------------------


def natural_units(seconds: Decimal) -> tuple[int, int]:
    """The longest and shortest unit that a duration needs, as places in UNIT_NAMES."""
    needed, rest = [], abs(seconds)
    for index, length in enumerate(_UNITS.values()):
        count, rest = divmod(rest, length)
        if count:
            needed.append(index)
    return (needed[0], needed[-1]) if needed else (0, 0)


def show_duration(value: dt.timedelta, form: Duration) -> str:
    seconds = Decimal(value // dt.timedelta(microseconds=1)).scaleb(-6)
    first, last = natural_units(seconds)
    if form.largest or form.smallest:
        first = UNIT_NAMES.index(form.largest or "weeks")
        last = UNIT_NAMES.index(form.smallest or "milliseconds")
    names = UNIT_NAMES[first : last + 1]
    shortest = _UNITS[names[-1]]
    rest = _whole(abs(seconds) / shortest) * shortest
    counts = []
    for name in names:
        count, rest = divmod(rest, _UNITS[name])
        counts.append(int(count))
    sign = "-" if seconds < 0 else ""
    if form.style == "numbers":
        return sign + _clock(names, counts)
    digits = current().digits
    letters, one, several = (words[first : last + 1] for words in current().words[2:])
    if form.style == "short":
        return sign + " ".join(f"{digits(str(count))}{letter}" for letter, count in zip(letters, counts, strict=True))
    words = (one[i] if count == 1 else several[i] for i, count in enumerate(counts))
    return sign + " ".join(f"{count} {word}" for word, count in zip(words, counts, strict=True))


def _clock(names: tuple[str, ...], counts: list[int]) -> str:
    text = ""
    for name, count in zip(names, counts, strict=True):
        if name == "milliseconds" and text:
            text += f".{count:03d}"
        else:
            text += (":" if text else "") + (f"{count:02d}" if name in ("minutes", "seconds") else str(count))
    return text
