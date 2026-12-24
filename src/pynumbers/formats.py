"""Data formats and controls: how a cell shows its value and how the user changes it."""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal

from .core import decimal128
from .core.checks import one_of
from .core.schema import new
from .values import from_seconds, to_seconds

_AUTO_PLACES = 253
_TEXT_PLACEHOLDER = "\ue421"
Negative = Literal["minus", "red", "parentheses", "red_parentheses"]
_NEGATIVE: tuple[Negative, ...] = ("minus", "red", "parentheses", "red_parentheses")
_DURATION_UNITS = {"weeks": 1, "days": 2, "hours": 4, "minutes": 8, "seconds": 16, "milliseconds": 32}
_UNIT_NAMES = {code: name for name, code in _DURATION_UNITS.items()}
_DURATION_STYLES = ("numbers", "short", "long")


class Format:
    """Base of all formats. ``slot`` names the cell field that holds the format."""

    __slots__ = ()
    slot: ClassVar[str] = "number_format"

    def to_record(self) -> Any:
        raise NotImplementedError


def _numeric(kind: int, places: int | None, negative: str, thousands: bool, **more: Any) -> Any:
    if places is not None and not isinstance(places, int):
        raise TypeError(f"decimals is a whole number, not {places!r}")
    if negative not in _NEGATIVE:
        raise ValueError(f"negative must be one of {', '.join(_NEGATIVE)}")
    return new(
        "NumberFormat",
        kind=kind,
        decimals=_AUTO_PLACES if places is None else places,
        negative_style=_NEGATIVE.index(negative),  # type: ignore[arg-type]
        thousands_separator=thousands,
        **more,
    )


@dataclass(frozen=True, slots=True)
class Number(Format):
    """``Number(2, thousands=True)`` shows 1,234.50. ``decimals=None`` shows as many as needed."""

    decimals: int | None = None
    thousands: bool = False
    negative: Negative = "minus"

    def to_record(self) -> Any:
        return _numeric(256, self.decimals, self.negative, self.thousands)


@dataclass(frozen=True, slots=True)
class Currency(Format):
    """An amount of money. ``code`` is an ISO code such as ``"EUR"``."""

    code: str = "USD"
    decimals: int | None = 2
    thousands: bool = True
    negative: Negative = "minus"
    accounting: bool = False
    slot: ClassVar[str] = "currency_format"

    def to_record(self) -> Any:
        if not re.fullmatch("[A-Z]{3}", self.code):
            raise ValueError(f"not an ISO currency code: {self.code!r}")
        more = {"currency_code": self.code, "accounting": self.accounting}
        return _numeric(257, self.decimals, self.negative, self.thousands, **more)


@dataclass(frozen=True, slots=True)
class Percentage(Format):
    """0.25 shows as 25%."""

    decimals: int | None = None
    thousands: bool = False
    negative: Negative = "minus"

    def to_record(self) -> Any:
        return _numeric(258, self.decimals, self.negative, self.thousands)


@dataclass(frozen=True, slots=True)
class Scientific(Format):
    """1234 shows as 1.23E+03."""

    decimals: int | None = 2

    def to_record(self) -> Any:
        return _numeric(259, self.decimals, "minus", False)


@dataclass(frozen=True, slots=True)
class Fraction(Format):
    """0.75 shows as 3/4. ``denominator`` fixes it (2, 4, 8, 16, 10, 100); otherwise up to ``digits``."""

    denominator: int | None = None
    digits: int = 3

    def to_record(self) -> Any:
        if self.denominator not in (None, 2, 4, 8, 10, 16, 100):
            raise ValueError("denominator must be 2, 4, 8, 10, 16 or 100")
        if self.digits not in (1, 2, 3):
            raise ValueError("digits must be 1, 2 or 3")
        return new(
            "NumberFormat",
            kind=262,
            fraction_accuracy=self.denominator or (1 << 32) - self.digits,
        )


@dataclass(frozen=True, slots=True)
class Base(Format):
    """A whole number in another base. A negative one shows with a minus or as two's complement."""

    base: int = 16
    places: int = 0
    minus_sign: bool = True

    def to_record(self) -> Any:
        if not 2 <= self.base <= 36:
            raise ValueError("base must be from 2 to 36")
        if not self.minus_sign and self.base not in (2, 8, 16):
            raise ValueError("two's complement needs base 2, 8 or 16")
        return new(
            "NumberFormat",
            kind=269,
            base=self.base,
            base_places=self.places,
            base_minus_sign=self.minus_sign,
        )


@dataclass(frozen=True, slots=True)
class Date(Format):
    """A date and time by a Unicode pattern, such as ``"d. M. yyyy HH:mm"``."""

    pattern: str = "yyyy-MM-dd"
    slot: ClassVar[str] = "date_format"

    def __post_init__(self) -> None:
        if "%" in self.pattern:
            raise ValueError(f"a date pattern has letters such as 'dd. MM. yyyy', not {self.pattern!r}")

    def to_record(self) -> Any:
        return new("NumberFormat", kind=261, date_pattern=self.pattern)


DurationUnit = Literal["weeks", "days", "hours", "minutes", "seconds", "milliseconds"]


@dataclass(frozen=True, slots=True)
class Duration(Format):
    """A length of time: ``"numbers"`` 1:30, ``"short"`` 1h 30m, ``"long"`` 1 hour 30 minutes."""

    largest: DurationUnit | None = None
    smallest: DurationUnit | None = None
    style: Literal["numbers", "short", "long"] = "short"
    slot: ClassVar[str] = "duration_format"

    def to_record(self) -> Any:
        automatic = self.largest is None and self.smallest is None
        for unit in (self.largest, self.smallest):
            one_of(unit, [None, *_DURATION_UNITS], "a unit")
        largest = _DURATION_UNITS[self.largest or "weeks"]
        smallest = _DURATION_UNITS[self.smallest or "milliseconds"]
        if largest > smallest:
            raise ValueError("largest must be a unit at least as long as smallest")
        return new(
            "NumberFormat",
            kind=268,
            duration_style=one_of(self.style, _DURATION_STYLES, "style"),
            duration_largest_unit=largest,
            duration_smallest_unit=smallest,
            duration_automatic_units=automatic,
        )


@dataclass(frozen=True, slots=True)
class Text(Format):
    """Shows the value exactly as typed."""

    slot: ClassVar[str] = "text_format"

    def to_record(self) -> Any:
        return new("NumberFormat", kind=260)


# -- Custom formats ------------------------------------------------------------------

_CONDITIONS = ("=", "<", "<=", ">", ">=")


@dataclass(frozen=True, slots=True)
class CustomNumber(Format):
    """A named number format by pattern, as in Format > Create Custom Format.

    ``0`` is a digit, ``#`` an optional digit, ``,`` groups thousands, and text goes in
    quotes: ``CustomNumber("Weight", "#,##0.0 'kg'")``. ``rules`` choose another pattern
    by value: ``rules=[("<", 0, "'minus '0")]``. ``scale`` multiplies the value first,
    so 0.001 shows thousands. ``¤`` marks the place of the ``currency`` symbol.
    """

    name: str
    pattern: str
    rules: tuple[tuple[str, float, str], ...] = ()
    scale: float = 1.0
    currency: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "rules", tuple(tuple(r) for r in self.rules))
        if len(self.rules) > 3:
            raise ValueError("Numbers allows at most 3 rules")
        for sign, _, _ in self.rules:
            if sign not in _CONDITIONS:
                raise ValueError(f"a rule starts with one of {' '.join(_CONDITIONS)}")

    @property
    def custom_type(self) -> int:
        return 274 if self.currency else 270

    def _pattern_record(self, pattern: str) -> Any:
        bare = re.sub(r"'[^']*'", "", pattern)
        digits = re.search(r"[#0,]*[#0](?:\.[#0]+)?|\.[#0]+", bare)
        whole, _, decimals = (digits[0] if digits else "").partition(".")
        record = new(
            "NumberFormat",
            kind=self.custom_type,
            thousands_separator="," in whole,
            accounting=False,
            fraction_accuracy=(1 << 32) - 3,
            custom_pattern=pattern,
            scale=self.scale,
            field_20=0,
            decimal_zeros_copy=decimals.count("0"),
            integer_digits=whole.count("0"),
            integer_digits_copy=whole.count("0"),
            decimal_zeros=decimals.count("0"),
            decimal_part_length=len(bare) - bare.rindex(".") if decimals else 0,
            optional_decimals=decimals.count("#"),
            decimal_places=len(decimals),
            zero_before_point="0" in bare,
            has_pattern=bool(whole),
        )
        if self.currency:
            record.currency_code = self.currency
        return record

    def to_custom(self) -> Any:
        custom = new(
            "CustomFormat",
            name=self.name,
            kind=270,
            format_kind=self.custom_type,
            format=self._pattern_record(self.pattern),
        )
        for sign, value, pattern in self.rules:
            custom.conditions.add(
                comparison=_CONDITIONS.index(sign),
                value=value,
                format=self._pattern_record(pattern),
            )
        return custom


@dataclass(frozen=True, slots=True)
class CustomDate(Format):
    """A named date format by Unicode pattern."""

    name: str
    pattern: str
    slot: ClassVar[str] = "date_format"
    custom_type: ClassVar[int] = 272

    def to_custom(self) -> Any:
        return new(
            "CustomFormat",
            name=self.name,
            kind=272,
            format_kind=272,
            format=_plain_custom(272, self.pattern),
        )


@dataclass(frozen=True, slots=True)
class CustomText(Format):
    """A named text format. ``{}`` marks the text: ``CustomText("Mail", "mailto:{}")``."""

    name: str
    pattern: str
    slot: ClassVar[str] = "text_format"
    custom_type: ClassVar[int] = 271

    def to_custom(self) -> Any:
        if self.pattern.count("{}") > 1:
            raise ValueError("a text format can hold the text once")
        return new(
            "CustomFormat",
            name=self.name,
            kind=271,
            format_kind=271,
            format=_plain_custom(271, self.pattern.replace("{}", _TEXT_PLACEHOLDER)),
        )


def _plain_custom(kind: int, pattern: str) -> Any:
    return new(
        "NumberFormat",
        kind=kind,
        thousands_separator=False,
        accounting=False,
        fraction_accuracy=(1 << 32) - 3,
        custom_pattern=pattern,
        scale=1.0,
        field_20=0,
        decimal_zeros_copy=0,
        integer_digits=0,
        integer_digits_copy=0,
        decimal_zeros=0,
        decimal_part_length=0,
        optional_decimals=0,
        decimal_places=0,
        zero_before_point=False,
        has_pattern=True,
    )


CustomFormat = CustomNumber | CustomDate | CustomText


# -- Controls ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Checkbox(Format):
    """A tick box for True and False."""

    slot: ClassVar[str] = "boolean_format"

    def to_record(self) -> Any:
        return new("NumberFormat", kind=263)


@dataclass(frozen=True, slots=True)
class Rating(Format):
    """Zero to five stars."""

    def to_record(self) -> Any:
        return new("NumberFormat", kind=267)


@dataclass(frozen=True, slots=True)
class Slider(Format):
    """A slider. ``format`` shows the number."""

    minimum: float = 0.0
    maximum: float = 100.0
    step: float = 1.0
    format: Format = field(default_factory=Number)


@dataclass(frozen=True, slots=True)
class Stepper(Format):
    """Arrows that step the number up and down."""

    minimum: float = 0.0
    maximum: float = 100.0
    step: float = 1.0
    format: Format = field(default_factory=Number)


@dataclass(frozen=True, slots=True)
class PopUp(Format):
    """A menu of texts, numbers, dates or booleans. ``allow_blank`` adds an empty first item."""

    items: Sequence[Any] = ()
    allow_blank: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.items, str):
            raise TypeError('give the items of a pop-up menu as a list: PopUp(["Yes", "No"])')
        object.__setattr__(self, "items", tuple(self.items))
        if not self.items:
            raise ValueError("a pop-up menu needs items")


Control = Checkbox | Rating | Slider | Stepper | PopUp
STEPPER, SLIDER, RATING, POPUP, TOGGLE = 4, 5, 6, 7, 8


def control_record(control: Format, menu: int | None = None) -> Any:
    """Return the ``CellControl`` of a control. ``menu`` is the pop-up's item list."""
    if isinstance(control, (Slider, Stepper)):
        if not control.minimum < control.maximum or control.step <= 0:
            raise ValueError("a control needs minimum < maximum and a step above 0")
        return new(
            "CellControl",
            kind=SLIDER if isinstance(control, Slider) else STEPPER,
            minimum=control.minimum,
            maximum=control.maximum,
            increment=control.step,
        )
    if isinstance(control, PopUp):
        spec = new(
            "CellControl",
            kind=POPUP,
            no_blank=not control.allow_blank,
        )
        spec.choices.id = menu or 0
        return spec
    if isinstance(control, Rating):
        return new(
            "CellControl",
            kind=RATING,
            minimum=0.0,
            maximum=5.0,
            increment=1.0,
        )
    return new("CellControl", kind=TOGGLE)


def format_from_record(record: Any, customs: dict[tuple[int, int], Any]) -> Format | None:
    """Decode a format. ``customs`` holds the custom formats of the document by UUID."""
    kind = record.kind
    places = None if record.decimals == _AUTO_PLACES else record.decimals
    negative = _NEGATIVE[record.negative_style] if record.negative_style < 4 else "minus"
    if kind == 256:
        return Number(places, record.thousands_separator, negative)
    if kind == 257:
        thousands = record.thousands_separator
        return Currency(record.currency_code, places, thousands, negative, record.accounting)
    if kind == 258:
        return Percentage(places, record.thousands_separator, negative)
    if kind == 259:
        return Scientific(places)
    if kind == 260:
        return Text()
    if kind == 261:
        return Date(record.date_pattern)
    if kind == 262:
        accuracy = record.fraction_accuracy
        return Fraction(None, (1 << 32) - accuracy) if accuracy > 1 << 31 else Fraction(accuracy)
    if kind == 263:
        return Checkbox()
    if kind == 267:
        return Rating()
    if kind == 268:
        style = _DURATION_STYLES[record.duration_style]
        if record.duration_automatic_units:
            return Duration(style=style)  # type: ignore[arg-type]
        units = (
            _UNIT_NAMES.get(record.duration_largest_unit),
            _UNIT_NAMES.get(record.duration_smallest_unit),
        )
        return Duration(*units, style)  # type: ignore[arg-type]
    if kind == 269:
        return Base(record.base, record.base_places, record.base_minus_sign)
    if kind in (270, 271, 272, 274):
        custom = customs.get((record.custom_format.low, record.custom_format.high))
        return None if custom is None else custom_from_record(custom)
    return None


def custom_from_record(custom: Any) -> CustomFormat:
    source = custom.format
    pattern = source.custom_pattern
    if custom.format_kind == 272:
        return CustomDate(custom.name, pattern)
    if custom.format_kind == 271:
        return CustomText(custom.name, pattern.replace(_TEXT_PLACEHOLDER, "{}"))
    rules = tuple(
        (
            _CONDITIONS[c.comparison],
            c.value,
            c.format.custom_pattern,
        )
        for c in custom.conditions
        if c.comparison < len(_CONDITIONS)
    )
    return CustomNumber(custom.name, pattern, rules, source.scale, source.currency_code or None)


def menu_record(control: PopUp) -> Any:
    """Return the item list of a pop-up menu. Its first item is always the blank one."""
    menu = new("ControlChoices")
    menu.choices.add(kind=1)
    for item in control.items:
        if isinstance(item, bool):
            value = {"value": item, "format": {"kind": 1}, "field_3": 0}
            menu.choices.add(kind=2, yes_no=value)
        elif isinstance(item, (int, float)):
            low, high = decimal128.split(item)
            entry = menu.choices.add(kind=4)
            entry.number.value = item
            entry.number.decimal_low, entry.number.decimal_high = low, high
            entry.number.format.CopyFrom(Number().to_record())
            entry.number.format_chosen = False
        elif isinstance(item, dt.date):
            value = {"seconds": to_seconds(item), "format": Date().to_record(), "format_chosen": False}
            menu.choices.add(kind=3, date=value)
        elif isinstance(item, str):
            value = {
                "value": item,
                "format": {"kind": 260},
                "format_chosen": False,
                "field_5": 0,
                "field_6": 0,
            }
            menu.choices.add(kind=5, text=value)
        else:
            raise TypeError(f"a pop-up item cannot be {type(item).__name__}")
    return menu


def menu_items(menu: Any) -> tuple[Any, ...]:
    items: list[Any] = []
    for entry in menu.choices:
        if entry.kind == 2:
            items.append(entry.yes_no.value)
        elif entry.kind == 3:
            items.append(from_seconds(entry.date.seconds))
        elif entry.kind == 4:
            number = entry.number.value
            items.append(int(number) if number == int(number) else number)
        elif entry.kind == 5:
            items.append(entry.text.value)
    return tuple(items)
