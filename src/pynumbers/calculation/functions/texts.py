"""Texts, searches and patterns."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from ...core.locales import current
from ...display import show_number
from ...formats import Currency
from ...formats import Number as NumberFormat
from .. import values as v
from ..scope import array_of, each, single, value_of
from ..values import OMITTED, Array, CalcError, Money, Shown, to_text
from .criteria import wildcards
from .maths import round_half
from .registry import Optional, anything, as_is, function, number, one, scalar, text, truth, whole

Pattern = re.Pattern


def _length(value: Any) -> int:
    value = whole(value)
    if value < 0:
        raise CalcError("a negative length is not allowed")
    return value


def _place(value: Any) -> int:
    value = whole(value)
    if value < 1:
        raise CalcError("places are counted from 1")
    return value


scalar("LEFT", text, Optional(_length, 1))(lambda source, size: source[:size])
scalar("RIGHT", text, Optional(_length, 1))(lambda source, size: source[-size:] if size else "")
scalar("MID", text, _place, _length)(lambda source, start, size: source[start - 1 : start - 1 + size])
scalar("LEN", text)(len)
scalar("LOWER", text)(str.lower)
scalar("UPPER", text)(str.upper)
scalar("TRIM", text)(lambda source: " ".join(part for part in source.split(" ") if part))
scalar("CLEAN", text)(lambda source: "".join(char for char in source if ord(char) > 31))
scalar("EXACT", text, text)(lambda a, b: a == b)
scalar("REPT", text, _length)(lambda source, times: source * times)
scalar("PLAINTEXT", text)(lambda source: source)
scalar("T", anything)(lambda value: value if type(value) is str else "")
scalar("REPLACE", text, _place, _length, text)(
    lambda source, start, size, new: source[: start - 1] + new + source[start - 1 + size :]
)


@scalar("PROPER", text)
def proper(source: str) -> str:
    return re.sub(r"[^\W\d_]+(?:'[^\W\d_]+)*", lambda m: m[0][0].upper() + m[0][1:].lower(), source)


@scalar("CHAR", whole)
def char(code: int) -> str:
    if not 32 <= code <= 0x10FFFF or 127 <= code < 160:
        raise CalcError("there is no such character")
    return chr(code)


@scalar("CODE", text)
def code(source: str) -> int:
    if not source:
        raise CalcError("the text is empty")
    return ord(source[0])


# -- numbers as text -----------------------------------------------------------------------------


@scalar("DOLLAR", number, Optional(whole, None))
def dollar(value: Any, places: int | None) -> Money:
    places = int(current().money[2]) if places is None else places
    negative = "parentheses" if "(" in current().money[5] else "minus"
    form = Currency(current().currency, decimals=max(places, 0), thousands=True, negative=negative)
    return Money(round_half(value, places), form)


@scalar("FIXED", number, Optional(whole, 2), Optional(truth, False))
def fixed(value: Any, places: int, plain: bool) -> str:
    return show_number(round_half(value, places), NumberFormat(max(places, 0), thousands=not plain))


@scalar("VALUE", anything)
def value_(source: Any) -> Any:
    if v.kind_of(source) in ("number", "blank"):
        return number(source)
    found = v.parse_number(source) if type(source) is str else None
    if found is None and type(source) is str and v.parse_date(source) is None:
        found = v.parse_fraction(source)
    if found is None:
        raise CalcError("the text is not a number")
    return found


@scalar("CURRENCYCODE", as_is)
def currencycode(value: Any) -> str:
    form = v.format_of(value)
    if v.kind_of(v.bare(value)) == "date":
        raise CalcError("a number is needed")
    return form.code if isinstance(form, Currency) else current().currency


# -- joining ------------------------------------------------------------------------------------------


@function("CONCAT", 1)
def concat(*args: Any) -> str:
    pieces = []
    for value, _ in each(args):
        if isinstance(value, CalcError):
            raise value
        pieces.append(to_text(value))
    return "".join(pieces)


scalar("CONCATENATE", *[Optional(text, "")] * 99)(lambda *parts: "".join(parts))


@function("TEXTJOIN", 3)
def textjoin(between: Any, skip_empty: Any, *args: Any) -> str:
    marks = [to_text(value) for value in array_of(between)]
    skip = one(skip_empty, truth, True)
    pieces = []
    for value, _ in each(args):
        if isinstance(value, CalcError):
            raise value
        piece = to_text(value)
        if piece or not skip:
            pieces.append(piece)
    joined = pieces[:1]
    for i, piece in enumerate(pieces[1:]):
        joined += [marks[i % len(marks)], piece]
    return "".join(joined)


def _strict(value: Any) -> str:
    if value is None:
        return '""'
    bare = v.bare(value)
    if isinstance(bare, CalcError):
        return ""
    if type(value) is Shown or v.kind_of(bare) in ("text", "date", "duration") or type(value) is Money:
        return '"' + to_text(value).replace('"', '""') + '"'
    return to_text(bare)


@function("ARRAYTOTEXT", 1, 2)
def arraytotext(values: Any, form: Any = 0) -> str:
    rows = array_of(values).rows
    if one(form, whole, 0):
        return "{" + ";".join(",".join(map(_strict, row)) for row in rows) + "}"
    return ", ".join("" if isinstance(x, CalcError) else to_text(x) for row in rows for x in row)


# -- searching -----------------------------------------------------------------------------------------


@scalar("REGEX", text, Optional(truth, True))
def regex(pattern: str, exact_case: bool) -> Pattern[str]:
    try:
        return re.compile(pattern, 0 if exact_case else re.IGNORECASE)
    except re.error as error:
        raise CalcError(f"the pattern is wrong: {error}") from None


def _wanted(value: Any) -> Any:
    """A text to look for, or a pattern from REGEX."""
    value = v.bare(value)
    return value if isinstance(value, re.Pattern) else to_text(value)


def _find(names: str, form: Callable[[str], Pattern[str]]) -> None:
    @scalar(names, _wanted, text, Optional(_place, 1))
    def run(wanted: Any, source: str, start: int) -> int:
        pattern = wanted if isinstance(wanted, re.Pattern) else form(wanted)
        found = pattern.search(source, start - 1)
        if not found or start > len(source) + 1:
            raise CalcError("the text was not found")
        return found.start() + 1


_find("FIND", lambda wanted: re.compile(re.escape(wanted)))
_find("FIND.CASEINSENSITIVE", lambda wanted: re.compile(re.escape(wanted), re.IGNORECASE))


def _shortest(wanted: str) -> Pattern[str]:
    return re.compile(wildcards(wanted).pattern.replace(".*", ".*?"), re.IGNORECASE | re.DOTALL)


_find("SEARCH", _shortest)


@scalar("COUNTMATCHES", text, _wanted)
def countmatches(source: str, wanted: Any) -> int:
    if isinstance(wanted, re.Pattern):
        return sum(1 for _ in wanted.finditer(source))
    if not wanted:
        raise CalcError("the text to look for is empty")
    return len(re.findall(f"(?={re.escape(wanted)})", source, re.IGNORECASE))


@scalar("SUBSTITUTE", text, _wanted, text, Optional(_place, None))
def substitute(source: str, old: Any, new: str, which: int | None) -> str:
    if not old:
        return source
    pattern = old if isinstance(old, re.Pattern) else re.compile(re.escape(old))
    seen = 0

    def swap(found: re.Match[str]) -> str:
        nonlocal seen
        seen += 1
        if which is not None and seen != which:
            return found[0]
        return re.sub(r"\$(\d)", lambda m: found[int(m[1])] or "", new) if isinstance(old, re.Pattern) else new

    return pattern.sub(swap, source)


@function("REGEX.EXTRACT", 2, 4)
def regex_extract(source: Any, pattern: Any, which: Any = 1, group: Any = 0) -> Any:
    source, pattern = one(source, text), one(pattern, _wanted)
    which, group = one(which, whole, 1), one(group, whole, 0)
    form = pattern if isinstance(pattern, re.Pattern) else regex_of(pattern)
    if group > form.groups:
        raise CalcError("the pattern has no such group")
    found = [match[group] or "" for match in form.finditer(source)]
    if not found or which > len(found) or -which > len(found):
        raise CalcError("the pattern was not found")
    return Array([found]) if which == 0 else found[which - 1 if which > 0 else which]


def regex_of(pattern: str) -> Pattern[str]:
    try:
        return re.compile(pattern)
    except re.error as error:
        raise CalcError(f"the pattern is wrong: {error}") from None


def _cut(source: str, wanted: Any, which: int) -> re.Match[str]:
    if not wanted or which == 0:
        raise CalcError("the text to look for is empty")
    pattern = wanted if isinstance(wanted, re.Pattern) else re.compile(re.escape(wanted), re.IGNORECASE)
    found = list(pattern.finditer(source))
    if abs(which) > len(found):
        raise CalcError("the text was not found")
    return found[which - 1 if which > 0 else which]


scalar("TEXTBEFORE", text, _wanted, Optional(whole, 1))(lambda s, wanted, n: s[: _cut(s, wanted, n).start()])
scalar("TEXTAFTER", text, _wanted, Optional(whole, 1))(lambda s, wanted, n: s[_cut(s, wanted, n).end() :])


@scalar("TEXTBETWEEN", text, _wanted, _wanted, Optional(whole, 1), Optional(whole, 1))
def textbetween(source: str, first: Any, second: Any, n: int, m: int) -> str:
    rest = source[_cut(source, first, n).end() :]
    return rest[: _cut(rest, second, m).start()]


@function("TEXTSPLIT", 2, 6)
def textsplit(
    source: Any, across: Any, down: Any = OMITTED, skip: Any = False, case: Any = True, pad: Any = OMITTED
) -> Array:
    flags = 0 if one(case, truth, True) else re.IGNORECASE
    skip = one(skip, truth, False)

    def split(part: str, marks: Any) -> list[str]:
        if value_of(marks) in (OMITTED, None):
            return [part]
        forms = [w.pattern if isinstance(w, re.Pattern) else re.escape(w) for w in map(_wanted, array_of(marks))]
        found = re.split("|".join(f"(?:{form})" for form in forms), part, flags=flags)
        return [piece for piece in found if piece] if skip else found

    rows: list[list[Any]] = [split(row, across) for row in split(one(source, text), down)]
    width = max(map(len, rows), default=0)
    if not width:
        raise CalcError("nothing is left of the text")
    filler = CalcError("no value") if pad is OMITTED else single(pad)
    return Array([row + [filler] * (width - len(row)) for row in rows])
