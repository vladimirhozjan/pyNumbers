"""Values while formulas are calculated: how they convert, compare and combine.

Numbers are ``int`` or ``Decimal``, as in the app, and ``float`` when a function such as SIN
made them. A blank cell is ``None``. An error is raised, or stands in an :class:`Array`.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from decimal import Decimal, DecimalException
from functools import cache, cmp_to_key
from operator import itemgetter
from typing import Any

from ..core.locales import Locale, current, spoken
from ..display import CURRENCIES, FIFTEEN_DIGITS, UNIT_NAMES, decimal, natural_units, show, symbol_of
from ..formats import Base, Currency, CustomDate, Date, Duration, Format, Number, Percentage
from ..values import on_calendar, on_time_line

NUMBERS = frozenset((int, float, Decimal))
_LARGEST = Decimal("1.7976931348623157E+308")
DAY = dt.timedelta(days=1)
_MICROSECOND = dt.timedelta(microseconds=1)
_UNIT_SECONDS = {"weeks": 604800, "days": 86400, "hours": 3600, "minutes": 60, "seconds": 1, "milliseconds": 0.001}


class CalcError(Exception):
    """A formula has no value. The text says why."""


class NeedsApp(Exception):
    """Only the app can calculate this, for example a stock price."""


class Omitted:
    """An argument that is there but empty, as the second one in ``IF(A1,,3)``."""


OMITTED = Omitted()


@dataclass
class Shown:
    """A value together with the format that it brings along, as from DOLLAR or a date cell."""

    value: Any
    format: Format
    fades: bool = False
    """The format shows only in texts; a cell keeps a plain number. So it is with money plus a number."""


class Money(Shown):
    """The result of DOLLAR: a number in arithmetic, a text in a cell."""


class Array:
    """A block of values, as rows. It does not change, so formulas share the blocks that they read."""

    __slots__ = ("_line", "_places", "_ranks", "rows")

    def __init__(self, rows: list[list[Any]]) -> None:
        self.rows = rows
        self._line: list[Any] | None = None
        self._places: dict[Any, list[int]] | None = None
        self._ranks: dict[str, tuple[list[Any], list[int]]] = {}

    @property
    def line(self) -> list[Any]:
        """All values, row after row."""
        if self._line is None:
            self._line = [value for row in self.rows for value in row]
        return self._line

    def places(self, value: Any) -> list[int]:
        """Where in the line a value stands; in rising order."""
        if self._places is None:
            self._places = {}
            for i, item in enumerate(self.line):
                if item is not None and not isinstance(item, CalcError):
                    self._places.setdefault(same_key(bare(item)), []).append(i)
        return self._places.get(same_key(0 if value is None else value), [])

    def ranks(self, kind: str) -> tuple[list[Any], list[int]]:
        """All values of one kind in rising order, ready for bisection, and where they stand."""
        found = self._ranks.get(kind)
        if found is None:
            items = [
                (RANK(item), i)
                for i, item in enumerate(self.line)
                if item is not None and not isinstance(item, CalcError) and kind_of(bare(item)) == kind
            ]
            items.sort(key=itemgetter(0))
            found = self._ranks[kind] = [rank for rank, _ in items], [i for _, i in items]
        return found

    @property
    def height(self) -> int:
        return len(self.rows)

    @property
    def width(self) -> int:
        return len(self.rows[0]) if self.rows else 0

    def __iter__(self) -> Iterator[Any]:
        return iter(self.line)

    def map(self, change: Callable[[Any], Any]) -> Array:
        """Change every value. An error in one leaves the others."""
        return Array([[attempt(change, value) for value in row] for row in self.rows])


def attempt(function: Callable[..., Any], *args: Any) -> Any:
    """Call a function for one place of an array: an error becomes the value there."""
    try:
        for arg in args:
            if isinstance(arg, CalcError):
                return arg
        return function(*args)
    except CalcError as error:
        return error


def broadcast(function: Callable[..., Any], args: tuple[Any, ...]) -> Array:
    """Call a function for each place of the arrays among the arguments."""
    arrays = [arg for arg in args if isinstance(arg, Array)]
    height, width = max(a.height for a in arrays), max(a.width for a in arrays)

    def pick(arg: Any, row: int, column: int) -> Any:
        if not isinstance(arg, Array):
            return arg
        down, across = 0 if arg.height == 1 else row, 0 if arg.width == 1 else column
        if down < arg.height and across < arg.width:
            return arg.rows[down][across]
        return CalcError("the arrays have different sizes")

    return Array([[attempt(function, *(pick(arg, r, c) for arg in args)) for c in range(width)] for r in range(height)])


# -- conversion ------------------------------------------------------------------------


def bare(value: Any) -> Any:
    """Remove a format that a value brings along."""
    return value.value if isinstance(value, Shown) else value


def to_number(value: Any) -> Any:
    """Return an int, a Decimal or a float."""
    kind = type(value)
    if kind in NUMBERS:
        return value
    if value is None or kind is Omitted:
        return 0
    if kind is Shown or kind is Money:
        if type(value.value) is dt.timedelta:
            unit = getattr(value.format, "largest", None)
            return in_unit(value.value, unit) if unit else to_number(value.value)
        return to_number(value.value)
    if kind is bool:
        return int(value)
    if kind is str:
        found = parse_number(value)
        if found is None:
            raise CalcError(f"“{value}” is not a number")
        return found
    if kind is dt.timedelta:
        return in_unit(value, UNIT_NAMES[natural_units(seconds_of(value))[0]])
    raise CalcError("a date is not a number" if isinstance(value, dt.date) else "a number is needed")


def seconds_of(value: dt.timedelta) -> Decimal:
    return Decimal(value // _MICROSECOND).scaleb(-6)


def duration_of(seconds: Any) -> dt.timedelta:
    try:
        return dt.timedelta(microseconds=round(decimal(seconds).scaleb(6)))
    except (OverflowError, DecimalException):
        raise CalcError("the duration is too long") from None


def in_unit(value: dt.timedelta, unit: str) -> Decimal:
    return seconds_of(value) / decimal(_UNIT_SECONDS[unit])


def to_real(value: Any) -> float:
    number = to_number(value)
    try:
        return float(number)
    except OverflowError:
        raise CalcError("the number is too large") from None


def to_whole(value: Any) -> int:
    """Cut the decimals off, after rounding away noise."""
    number = to_number(value)
    return number if type(number) is int else int(tidy(number))


def tidy(number: Any) -> Decimal:
    """A number with the 15 digits that the app shows and compares."""
    return FIFTEEN_DIGITS.plus(number if type(number) is Decimal else Decimal(number))


def to_text(value: Any) -> str:
    kind = type(value)
    if kind is str:
        return value
    if kind is Shown or kind is Money:
        return show(value.value, value.format)
    if kind is Omitted:
        return ""
    if isinstance(value, dt.date):
        return show(value, Date(current().short_date))
    if kind is float:
        value = Decimal(value)
    return show(value)


def to_truth(value: Any) -> bool:
    value = bare(value)
    kind = type(value)
    if kind is bool:
        return value
    if kind in NUMBERS:
        return value != 0
    if value is None or kind is Omitted:
        return False
    if kind is str and value.upper() in current().words[:2]:
        return value.upper() == current().words[0]
    raise CalcError("TRUE or FALSE is needed")


def to_date(value: Any) -> dt.datetime:
    value = bare(value)
    if isinstance(value, dt.datetime):
        return value
    if type(value) is str:
        found = parse_date(value)
        if found is not None:
            return found
    raise CalcError("a date is needed")


def to_duration(value: Any) -> dt.timedelta:
    value = bare(value)
    if type(value) is dt.timedelta:
        return value
    if type(value) is str:
        found = parse_duration(value)
        if found is not None:
            return found
    raise CalcError("a duration is needed")


def now() -> dt.datetime:
    return dt.datetime.now().replace(microsecond=0)


# -- text to values -----------------------------------------------------------------------

_CLOCK = re.compile(r"(\d{1,2})(?::(\d\d))?(?::(\d\d)(?:\.\d+)?)?\s*(\D+)?")
_FRACTION = re.compile(r"(-)?\s?(?:(\d+) )?(\d+) ?/ ?(\d+)")
_LENGTH = re.compile(r"\s*(\d+(?:[.,]\d+)?)\s*([^\W\d_]+)")
_IN_SECONDS = tuple(decimal(_UNIT_SECONDS[name]) for name in UNIT_NAMES)
_DAY_BY_SIGNS = re.compile(r"(\d{4})\s?[年년]\s?(\d{1,2})\s?[月월]\s?(\d{1,2})\s?[日일]")


class _Reader:
    """What texts mean in one language."""

    def __init__(self, locale: Locale) -> None:
        self.halves = [half.casefold() for half in (*locale.halves, "am", "pm")]
        self.order, self.months = locale.order, {}
        for names in locale.months:
            for number, name in enumerate(names, 1):
                self.months.setdefault(name.casefold().rstrip("."), number)
        self.units = {}
        for names in locale.words[2:]:
            self.units |= {name.casefold(): seconds for name, seconds in zip(names, _IN_SECONDS, strict=True)}
        mark, group = re.escape(locale.decimal_mark), locale.group_mark
        self.decimal_mark, self.groups = locale.decimal_mark, group + ("\u00a0 " if group.isspace() else "")
        signs = "|".join(re.escape(symbol) for symbol in {symbol_of(code) for code in CURRENCIES} | {locale.currency})
        group = f"[{re.escape(self.groups)}]"
        minus = f"[+{re.escape(locale.minus[-1])}-]"
        self.number = re.compile(
            rf"({minus}?)\s?(?:{signs})?\s?({minus}?)"
            rf"((?:\d{{1,3}}(?:{group}\d{{3}})+|\d+)?(?:{mark}\d*)?(?:[eE][+-]?\d+)?)"
            rf"\s?(?:([%٪])|(?:{signs}))?"
        )
        self.dates = list(self._date_forms(locale))

    def _date_forms(self, locale: Locale) -> Iterator[tuple[re.Pattern[str], str]]:
        names = "|".join(sorted(map(re.escape, self.months), key=len, reverse=True))
        name, day, year = rf"({names})(?!\w)\.?", r"(\d{1,2})", r"(\d{4}|\d\d)(?!\d)"
        dotted = not locale.short.startswith("M")
        gap = r"(?:[-/\u200f]+|\. ?)" if dotted else "[-/]"
        order = locale.order
        short = "dm" if locale.moment.startswith("d") else order.replace("y", "")
        forms = [
            (_DAY_BY_SIGNS.pattern, "ymd"),
            (rf"(\d{{4}}){gap}{day}{gap}{day}(?!\d)\.?", "ymd"),
            (gap.join({"d": day, "m": day, "y": year}[part] for part in order) + (r"\.?" if dotted else ""), order),
            (rf"{day}/{day}", short),
            (rf"{name} {day},? (\d{{4}})", "mdy"),
            (rf"{day}\.?(?:[ -]| de )?{name},?(?:[ -]| de )?{year}", "dmy"),
            (rf"(\d{{4}})\.? {name} {day}\.?", "ymd"),
            (rf"{name}(?: de)? (\d{{4}})", "my"),
            (rf"{name} {day}\.?", "md"),
            (rf"{day}\.?[ -]?{name}", "dm"),
            (name, "m"),
        ]
        if "." in locale.short and short == "dm":
            forms.insert(3, (rf"{day}\. ?{day}\.?(?!\d)", "dm"))
        for pattern, parts in forms:
            yield re.compile(pattern, re.IGNORECASE), parts


def _reads() -> _Reader:
    return _reader(spoken())


@cache
def _reader(_name: str) -> _Reader:
    return _Reader(current())


def parse_number(text: str) -> Decimal | None:
    text = text.strip()
    if text.startswith("(") and text.endswith(")"):
        inner = parse_number(text[1:-1])
        return None if inner is None else -inner
    reader = _reads()
    found = reader.number.fullmatch(text)
    if not found or not any(char.isdigit() for char in found[3]) or (found[1] and found[2]):
        return None
    digits = "".join(char for char in found[3] if char not in reader.groups)
    number = Decimal(digits.replace(reader.decimal_mark, "."))
    if found[4]:
        number = number.scaleb(-2)
    return number if (found[1] or found[2] or "+") == "+" else -number


def money_in(text: str) -> Currency | None:
    """Return the currency that a text such as ``£6`` names."""
    return next((Currency(code) for code in CURRENCIES if symbol_of(code) in text), None)


def parse_fraction(text: str) -> Decimal | None:
    """Read ``1 1/2``."""
    found = _FRACTION.fullmatch(text.strip())
    if not found or not int(found[4]):
        return None
    number = int(found[2] or 0) + Decimal(int(found[3])) / int(found[4])
    return -number if found[1] else number


def parse_time(text: str) -> dt.time | None:
    found = _CLOCK.fullmatch(text.strip())
    half = found and (found[4] or "").strip().casefold()
    if not found or not (found[2] or half):
        return None
    hour, minute, second = int(found[1]), int(found[2] or 0), int(found[3] or 0)
    if half:
        halves = _reads().halves
        if half not in halves or not 1 <= hour <= 12:
            return None
        hour = hour % 12 + 12 * (halves.index(half) % 2)
    return dt.time(hour, minute, second) if hour < 24 and minute < 60 and second < 60 else None


def parse_date(text: str) -> dt.datetime | None:
    """Read a date as people write it in the current language. A time alone means today."""
    text = text.strip()
    today, reader = now().date(), _reads()
    alone = parse_time(text)
    if alone is not None:
        return dt.datetime.combine(today, alone)
    for form, order in reader.dates:
        found = form.match(text)
        if not found:
            continue
        rest = text[found.end() :]
        time = parse_time(rest.lstrip(", ")) if rest else dt.time()
        if time is None:
            continue
        parts = dict(zip(order, found.groups(), strict=True))
        month = parts["m"]
        number = int(month) if month.isdigit() else reader.months[month.casefold()]
        year = int(parts.get("y", today.year))
        if len(parts.get("y", "")) == 2:
            year += 1900 if year > 50 else 2000
        try:
            return dt.datetime.combine(dt.date(year, number, int(parts.get("d", 1))), time)
        except ValueError:
            return None
    return None


def parse_duration(text: str) -> dt.timedelta | None:
    text = text.strip()
    sign = -1 if text.startswith("-") else 1
    text = text.lstrip("-")
    clock = re.fullmatch(r"(?:(\d+):)?(\d+):(\d+)", text)
    if clock:
        hours, minutes, seconds = (int(part or 0) for part in clock.groups())
        return sign * dt.timedelta(hours=hours, minutes=minutes, seconds=seconds)
    at, total, reader = 0, Decimal(0), _reads()
    while at < len(text):
        found = _LENGTH.match(text, at)
        unit = reader.units.get(found[2].casefold()) if found else None
        if not found or unit is None:
            return None
        total += Decimal(found[1].replace(reader.decimal_mark, ".")) * unit
        at = found.end()
    return sign * duration_of(total) if at else None


def from_text(text: str) -> Any:
    """What a text means in arithmetic: a number, a duration or a date."""
    for parse in (parse_number, parse_duration, parse_date, parse_fraction):
        found = parse(text)
        if found is not None:
            return found
    raise CalcError(f"“{text}” is not a number")


# -- arithmetic --------------------------------------------------------------------------


def _term(value: Any) -> Any:
    """Prepare an operand: a number, a date or a duration."""
    kind = type(value)
    if kind is str:
        return from_text(value)
    if value is None or kind is Omitted:
        return 0
    return int(value) if kind is bool else value


def _factor(value: Any) -> Any:
    """Prepare an operand of × or ÷. There ``1/2`` is a fraction and not a date."""
    found = parse_fraction(value) if type(value) is str else None
    return _term(value) if found is None else found


def exact(value: Any) -> Any:
    return Decimal(value) if type(value) is float else value


def checked(number: Any) -> Any:
    if type(number) is Decimal and not -_LARGEST <= number <= _LARGEST:
        raise CalcError("the number is too large")
    return number


def _moved(moment: dt.datetime, by: Any) -> dt.datetime:
    try:
        by = by if type(by) is dt.timedelta else duration_of(exact(by) * 86400)
        return on_calendar(on_time_line(moment) + by)
    except OverflowError:
        raise CalcError("Python has no such date") from None


def _units(value: Any) -> tuple[int, int]:
    """Longest and shortest unit that a duration shows."""
    if isinstance(value, Shown):
        form = value.format
        if isinstance(form, Duration) and form.largest and form.smallest:
            return UNIT_NAMES.index(form.largest), UNIT_NAMES.index(form.smallest)
        value = value.value
    return natural_units(seconds_of(value))


def with_units(value: dt.timedelta, first: int, last: int) -> Shown:
    return Shown(value, Duration(UNIT_NAMES[first], UNIT_NAMES[max(first, last)]))  # type: ignore[arg-type]


def _loose(form: Any) -> Any:
    return replace(form, decimals=None)


def merged(left: Format | None, right: Format | None, sign: str = "+") -> Format | None:
    """Decide which format a result keeps of two operands, as the app does."""
    if left is None or right is None:
        return None if sign == "/" and left is None else left or right
    kinds = type(left), type(right)
    if kinds == (Currency, Currency):
        if sign in "*/":
            return None
        if left.code != right.code:  # type: ignore[union-attr]
            raise CalcError("amounts in two currencies cannot be added")
        return left if left == right else _loose(left)
    if left == right:
        return left
    if kinds == (Percentage, Percentage):
        return _loose(left)
    if Currency in kinds and Percentage in kinds:
        return None if sign == "+" else _loose(left if kinds[0] is Currency else right)
    if Currency in kinds and Number in kinds:
        return left if kinds[0] is Number else right
    if Currency in kinds and Base in kinds:
        return left if kinds[0] is Currency else right
    return None


def format_of(value: Any) -> Format | None:
    return value.format if isinstance(value, Shown) else None


def with_format(value: Any, form: Format | None, fades: bool = False) -> Any:
    return value if form is None else Shown(value, form, fades and isinstance(form, Currency))


def _format_after(sign: str, left: Any, right: Any, result: Any) -> Any:
    """Give a result the format that the operands leave to it."""
    forms = format_of(left), format_of(right)
    if type(result) is dt.timedelta:
        spans = [_units(v) for v in (left, right) if type(bare(v)) is dt.timedelta]
        chosen = [_units(v) for v in (left, right) if isinstance(v, Shown) and getattr(v.format, "largest", None)]
        spans = chosen or spans
        return with_units(result, min(s[0] for s in spans), max(s[1] for s in spans)) if spans else result
    if isinstance(result, dt.datetime):
        return with_format(result, next((f for f in forms if isinstance(f, (Date, CustomDate))), None))
    if type(left) is type(right) is Money or isinstance(forms[0] or forms[1], (Duration, Date)):
        return result
    return with_format(result, merged(*forms, sign), sign == "+" and None in forms)


def add(left: Any, right: Any) -> Any:
    if type(left) in NUMBERS and type(right) in NUMBERS:
        return checked(exact(left) + exact(right))
    a, b = bare(_term(left)), bare(_term(right))
    if isinstance(a, dt.datetime):
        if isinstance(b, dt.datetime):
            raise CalcError("two dates cannot be added")
        result: Any = _moved(a, b)
    elif isinstance(b, dt.datetime):
        result = _moved(b, a)
    elif type(a) is type(b) is dt.timedelta:
        result = a + b
    elif dt.timedelta in (type(a), type(b)) and 0 in (a, b):
        result = a or b or dt.timedelta()
    else:
        result = checked(exact(_plain_number(left, a)) + exact(_plain_number(right, b)))
    return _format_after("+", left, right, result)


def _plain_number(value: Any, term: Any) -> Any:
    """The number in an operand; a duration counts in its own unit."""
    return to_number(value if isinstance(value, Shown) else term) if type(term) is dt.timedelta else term


def subtract(left: Any, right: Any) -> Any:
    if type(left) in NUMBERS and type(right) in NUMBERS:
        return checked(exact(left) - exact(right))
    a, b = bare(_term(left)), bare(_term(right))
    if isinstance(a, dt.datetime):
        if isinstance(b, dt.datetime):
            span = on_time_line(a) - on_time_line(b)
            first, last = natural_units(seconds_of(span))
            return with_units(span, max(first, 1), last)
        result: Any = _moved(a, -b)
    elif isinstance(b, dt.datetime):
        raise CalcError("a date cannot be subtracted from that")
    elif type(a) is type(b) is dt.timedelta:
        result = a - b
    elif type(a) is dt.timedelta and b == 0:
        result = a
    else:
        result = checked(exact(_plain_number(left, a)) - exact(_plain_number(right, b)))
    return _format_after("+", left, right, result)


def _no_dates(*values: Any) -> None:
    if any(isinstance(value, dt.datetime) for value in values):
        raise CalcError("a date cannot be used here")


def multiply(left: Any, right: Any) -> Any:
    if type(left) in NUMBERS and type(right) in NUMBERS:
        return checked(exact(left) * exact(right))
    a, b = bare(_factor(left)), bare(_factor(right))
    _no_dates(a, b)
    spans = (type(a) is dt.timedelta) + (type(b) is dt.timedelta)
    money = isinstance(format_of(left), Currency) or isinstance(format_of(right), Currency)
    if spans == 1 and not money:
        span, factor = (a, b) if type(a) is dt.timedelta else (b, a)
        result: Any = duration_of(seconds_of(span) * exact(factor))
    else:
        result = checked(exact(_plain_number(left, a)) * exact(_plain_number(right, b)))
    return result if spans and money else _format_after("*", left, right, result)


def divide(left: Any, right: Any) -> Any:
    a, b = bare(_factor(left)), bare(_factor(right))
    _no_dates(a, b)
    if not b:
        raise CalcError("division by zero")
    if type(a) is dt.timedelta:
        if type(b) is dt.timedelta:
            return seconds_of(a) / seconds_of(b)
        if isinstance(format_of(right), Currency):
            return Decimal(exact(_plain_number(left, a))) / exact(b)
        result: Any = duration_of(seconds_of(a) / exact(b))
    else:
        result = checked(Decimal(exact(a)) / exact(_plain_number(right, b)))
    return _format_after("/", left, right, result)


def power(left: Any, right: Any) -> Any:
    _no_dates(bare(left), bare(right))
    base, exponent = to_real(left), to_real(right)
    if base == 0 and exponent <= 0:
        raise CalcError("0 can only be raised to a positive power")
    try:
        result = base**exponent
    except OverflowError:
        raise CalcError("the number is too large") from None
    if isinstance(result, complex):
        raise CalcError("a negative number has no such power")
    return with_format(result, merged(format_of(left), format_of(right)), fades=True)


def negate(value: Any) -> Any:
    term = _term(value)
    _no_dates(bare(term))
    return Shown(-term.value, term.format) if isinstance(term, Shown) else -term


def percent(value: Any) -> Any:
    term = bare(_term(value))
    if type(term) not in NUMBERS or isinstance(format_of(value), Currency):
        raise CalcError("a number is needed before %")
    return Shown(exact(term) / Decimal(100), Percentage())


def join(left: Any, right: Any) -> str:
    return to_text(left) + to_text(right)


# -- comparison --------------------------------------------------------------------------


def kind_of(value: Any) -> str:
    kind = type(value)
    if kind in NUMBERS:
        return "number"
    if kind is str:
        return "text"
    if kind is bool:
        return "truth"
    if kind is dt.timedelta:
        return "duration"
    return "blank" if value is None or kind is Omitted else "date"


_BLANK_AS = {"number": 0, "text": "", "truth": False, "duration": dt.timedelta(), "date": dt.datetime.min}


def _pair(left: Any, right: Any) -> tuple[str, Any, str, Any]:
    left, right = bare(left), bare(right)
    a, b = kind_of(left), kind_of(right)
    if a == "blank":
        a = b if b != "blank" else "number"
        left = _BLANK_AS[a]
    if b == "blank":
        b, right = a, _BLANK_AS[a]
    if a == b == "number":
        if type(left) is not int or type(right) is not int:
            left, right = tidy(left), tidy(right)
    elif a == b == "text":
        left, right = left.casefold(), right.casefold()
    return a, left, b, right


def _zero_as_span(a: str, left: Any, b: str, right: Any) -> tuple[str, Any, str, Any]:
    """A duration can be compared with 0, but with no other number."""
    if {a, b} == {"number", "duration"} and 0 in (left, right):
        zero = dt.timedelta()
        return "duration", left or zero, "duration", right or zero
    return a, left, b, right


def equal(left: Any, right: Any) -> bool:
    if type(left) is int and type(right) is int:
        return left == right
    a, left, b, right = _zero_as_span(*_pair(left, right))
    if {a, b} == {"number", "duration"}:
        raise CalcError("a number and a duration cannot be compared")
    return a == b and left == right


def order(left: Any, right: Any) -> int:
    """Return -1, 0 or 1. Texts come after numbers, durations and dates."""
    a, left, b, right = _zero_as_span(*_pair(left, right))
    if a != b:
        if "truth" in (a, b) or "text" not in (a, b):
            raise CalcError("these values cannot be compared")
        return 1 if a == "text" else -1
    return (left > right) - (left < right)


RANK = cmp_to_key(order)


def same_key(value: Any) -> tuple[str, Any]:
    """The same for values that are equal in lookups."""
    kind = kind_of(value)
    return kind, tidy(value) if kind == "number" else value.casefold() if kind == "text" else value


def result_value(value: Any) -> Any:
    """Prepare a result for a cell: numbers with 15 digits, no blank."""
    if type(value) is Money:
        return to_text(value)
    value = bare(value)
    if value is None or type(value) is Omitted:
        return 0
    if type(value) in (float, Decimal) or (type(value) is int and abs(value) >= 10**15):
        number = tidy(checked(Decimal(value)))
        whole = int(number) if abs(number) < 10**15 else number
        return whole if whole == number else number
    return value
