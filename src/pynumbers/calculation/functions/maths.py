"""Arithmetic, rounding, trigonometry and matrices."""

from __future__ import annotations

import datetime as dt
import math
import random
from collections.abc import Callable
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_UP, ROUND_UP, Decimal
from typing import Any

from .. import values as v
from ..scope import array_of, each, single, value_of
from ..values import Array, CalcError, Money, tidy
from .registry import Optional, as_is, function, number, one, real, scalar, truth, whole

Decimals = list[Any]
_MIXED = object()  # Values with formats that do not go together.


def _exact(value: Any) -> Any:
    return v.exact(value)


# -- functions of one real number ------------------------------------------------------------


def _curve(name: str, formula: Callable[[float], float]) -> None:
    @scalar(name, real)
    def run(x: float) -> float:
        try:
            return formula(x)
        except (ValueError, OverflowError, ZeroDivisionError):
            raise CalcError(f"{name} has no value there") from None


for _name, _formula in {
    "ACOS": math.acos,
    "ACOSH": math.acosh,
    "ACOT": lambda x: math.pi / 2 - math.atan(x),
    "ACOTH": lambda x: math.atanh(1 / x),
    "ASIN": math.asin,
    "ASINH": math.asinh,
    "ATAN": math.atan,
    "ATANH": math.atanh,
    "COS": math.cos,
    "COSH": math.cosh,
    "COT": lambda x: 1 / math.tan(x),
    "COTH": lambda x: 1 / math.tanh(x),
    "CSC": lambda x: 1 / math.sin(x),
    "CSCH": lambda x: 1 / math.sinh(x),
    "DEGREES": math.degrees,
    "EXP": math.exp,
    "LN": math.log,
    "LOG10": math.log10,
    "RADIANS": math.radians,
    "SEC": lambda x: 1 / math.cos(x),
    "SECH": lambda x: 1 / math.cosh(x),
    "SIN": math.sin,
    "SINH": math.sinh,
    "SQRT": math.sqrt,
    "SQRTPI": lambda x: math.sqrt(x * math.pi),
    "TAN": math.tan,
    "TANH": math.tanh,
}.items():
    _curve(_name, _formula)

function("PI", 0, 0)(lambda: math.pi)


@scalar("ATAN2", real, real)
def atan2(x: float, y: float) -> float:
    if x == y == 0:
        raise CalcError("ATAN2 has no value there")
    return math.atan2(y, x)


@scalar("LOG", real, Optional(real, 10.0))
def log(x: float, base: float) -> float:
    if x <= 0 or base <= 0 or base == 1:
        raise CalcError("LOG needs a positive number and a base other than 1")
    return math.log10(x) if base == 10 else math.log2(x) if base == 2 else math.log(x) / math.log(base)


scalar("POWER", as_is, as_is)(v.power)


@scalar("ABS", as_is)
def abs_(value: Any) -> Any:
    bare = v.bare(value)
    if v.kind_of(bare) == "date":
        raise CalcError("a date has no absolute value")
    if v.kind_of(bare) == "duration":
        return v.negate(value) if bare.total_seconds() < 0 else value
    return _kept(abs(number(value)), value)


# -- rounding --------------------------------------------------------------------------------


def _plain(value: Any) -> Any:
    if v.kind_of(v.bare(value)) == "duration":
        raise CalcError("a duration cannot be rounded")
    return number(value)


def _kept(result: Any, value: Any) -> Any:
    return result if type(value) is Money else v.with_format(result, v.format_of(value))


def _round(value: Any, places: int, way: str) -> Any:
    value = tidy(value)
    if places > 300:
        return value
    if places < -300:
        return 0
    return value.quantize(Decimal(1).scaleb(-places), way) if value.adjusted() + places < 33 else value


def round_half(value: Any, places: int = 0) -> Any:
    return _round(value, places, ROUND_HALF_UP)


scalar("ROUND", _plain, Optional(whole, 0))(round_half)
scalar("ROUNDDOWN TRUNC", _plain, Optional(whole, 0))(lambda x, places: _round(x, places, ROUND_DOWN))
scalar("ROUNDUP", _plain, Optional(whole, 0))(lambda x, places: _round(x, places, ROUND_UP))
scalar("INT", _plain)(lambda x: _round(x, 0, ROUND_FLOOR))


def _to_multiple(value: Any, step: Any, way: str) -> Any:
    return _exact((tidy(value) / tidy(step)).normalize().quantize(Decimal(1), way)) * _exact(step)


@scalar("CEILING", _plain, number)
def ceiling(value: Any, step: Any) -> Any:
    if not step:
        return 0
    if value * step < 0:
        raise CalcError("both numbers must have the same sign")
    return _to_multiple(value, step, ROUND_CEILING)


@scalar("FLOOR", _plain, number)
def floor(value: Any, step: Any) -> Any:
    if not step or value * step < 0:
        raise CalcError("both numbers must have the same sign")
    return _to_multiple(value, step, ROUND_FLOOR)


@scalar("MROUND", _plain, number)
def mround(value: Any, step: Any) -> Any:
    if not step:
        return 0
    if _exact(value) * _exact(step) < 0:
        raise CalcError("both numbers must have the same sign")
    return _to_multiple(value, step, ROUND_HALF_UP)


@scalar("EVEN", _plain)
def even(value: Any) -> Any:
    return _to_multiple(value, 2, ROUND_UP)


@scalar("ODD", _plain)
def odd(value: Any) -> Any:
    size = abs(tidy(value))
    size = 2 * ((size - 1) / 2).to_integral_value(ROUND_CEILING) + 1 if size > 1 else 1
    return -size if value < 0 else size


scalar("SIGN", number)(lambda x: (x > 0) - (x < 0))


def _divided(names: str) -> Callable[[Callable[[Any, Any], Any]], Any]:
    """Declare a function of two numbers or two durations."""

    def decorate(formula: Callable[[Any, Any], Any]) -> Any:
        @scalar(names, as_is, as_is)
        def run(value: Any, by: Any) -> Any:
            a, b = v.bare(value), v.bare(by)
            spans = (type(a) is dt.timedelta) + (type(b) is dt.timedelta)
            if spans == 1:
                raise CalcError("a duration can only be divided by a duration")
            if not b:
                raise CalcError("division by zero")
            if spans and formula is mod:
                return v.add(v.duration_of(formula(v.seconds_of(a), v.seconds_of(b))), v.multiply(value, 0))
            result = formula(number(value), number(by))
            form = v.merged(v.format_of(value), v.format_of(by))
            return v.with_format(result, form, fades=formula is not mod)

        return run

    return decorate


def mod(value: Any, by: Any) -> Any:
    value, by = Decimal(_exact(value)), Decimal(_exact(by))
    return value - by * (value / by).to_integral_value(ROUND_FLOOR)


_divided("MOD")(mod)


@_divided("QUOTIENT")
def quotient(value: Any, by: Any) -> int:
    return int(Decimal(_exact(value)) / _exact(by))


# -- whole numbers ------------------------------------------------------------------------------


def _count(value: Any) -> int:
    value = whole(value)
    if value < 0:
        raise CalcError("a negative number is not allowed")
    return value


def _large(value: int) -> int:
    if value.bit_length() > 1024:
        raise CalcError("the number is too large")
    return value


scalar("FACT", _plain)(lambda n: _large(math.factorial(min(_count(n), 200))))
scalar("FACTDOUBLE", _count)(lambda n: _large(math.prod(range(min(n, 400), 0, -2))))


def _choice(name: str, formula: Callable[[int, int], int], may_exceed: bool = False) -> None:
    @scalar(name, _count, _count)
    def run(n: int, k: int) -> int:
        if k > n and not may_exceed:
            raise CalcError(f"{name} cannot choose more items than there are")
        return _large(formula(n, k))


_choice("COMBIN", math.comb)


def _repeated(n: int, k: int) -> int:
    if not n and k:
        raise CalcError("there is nothing to choose from")
    return math.comb(n + k - 1, k) if k else 1


_choice("COMBINA", _repeated, may_exceed=True)
_choice("PERMUT", math.perm)
_choice("PERMUTATIONA", lambda n, k: n**k, may_exceed=True)


def numbers_in(args: tuple[Any, ...]) -> Decimals:
    """Numbers among the arguments. In ranges other values do not count."""
    found = []
    for value, from_range in each(args):
        if isinstance(value, CalcError):
            raise value
        if not from_range:
            if type(v.bare(value)) is bool:
                raise CalcError("a number is needed")
            found.append(_exact(number(value)))
        elif v.kind_of(v.bare(value)) == "number":
            found.append(_exact(v.bare(value)))
    return found


def _counted(names: str, combine: Callable[..., int], strict: bool = False) -> None:
    """Declare a function of whole numbers. Its result has the format of the first formatted one."""

    def run(*args: Any) -> Any:
        counts, form = [], None
        for value, _ in each(args):
            if isinstance(value, CalcError):
                raise value
            own, bare = v.format_of(value), v.bare(value)
            if v.kind_of(bare) == "duration" or (strict and v.kind_of(bare) != "number"):
                raise CalcError("a number is needed")
            if strict and isinstance(own, v.Currency):
                raise CalcError("a number is needed, not an amount of money")
            if bare is not None:
                counts.append(_count(number(bare)))
                form = form or own
        return v.with_format(_large(combine(*counts)), form, fades=True)

    function(names, 1)(run)


_counted("GCD", math.gcd)
_counted("LCM", math.lcm)


_counted("MULTINOMIAL", lambda *n: math.factorial(sum(n)) // math.prod(map(math.factorial, n)), strict=True)


def _bits(value: Any) -> int:
    value = number(value)
    if value < 0 or value != int(value) or value >= 1 << 48:
        raise CalcError("a whole number from 0 to 2^48 is needed")
    return int(value)


scalar("BITAND", _bits, _bits)(lambda a, b: a & b)
scalar("BITOR", _bits, _bits)(lambda a, b: a | b)
scalar("BITXOR", _bits, _bits)(lambda a, b: a ^ b)


def _shift(value: int, by: int) -> int:
    result = value << by if by >= 0 else value >> -by
    if abs(by) > 53 or result >= 1 << 48:
        raise CalcError("the shifted number is too large")
    return result


scalar("BITLSHIFT", _bits, whole)(_shift)
scalar("BITRSHIFT", _bits, whole)(lambda value, by: _shift(value, -by))
scalar("DELTA", number, number)(lambda a, b: int(v.equal(a, b)))
scalar("GESTEP", number, number)(lambda a, b: int(v.order(a, b) >= 0))

_ROMAN = list(zip("MDCLXVI", (1000, 500, 100, 50, 10, 5, 1), strict=True))


def _roman_style(value: Any) -> int:
    value = v.bare(value)
    if type(value) is str:
        raise CalcError("a style from 0 to 4 is needed")
    return (0 if value else 4) if type(value) is bool else whole(value)


@scalar("ROMAN", whole, Optional(_roman_style, 0))
def roman(value: int, style: int) -> str:
    """Styles above 0 allow shorter forms: 499 is CDXCIX, LDVLIV, XDIX, VDIV or ID."""
    if not 0 <= value <= 3999 or not 0 <= style <= 4:
        raise CalcError("ROMAN needs a number up to 3999 and a style from 0 to 4")
    text = ""
    for at in range(0, 7, 2):
        digit = value // _ROMAN[at][1]
        if digit % 5 == 4:
            high, low, steps = (at - 1 if digit == 4 else at - 2), at, 0
            while steps < style and low < 6:
                steps += 1
                if _ROMAN[high][1] - _ROMAN[low + 1][1] <= value:
                    low += 1
                else:
                    break
            text += _ROMAN[low][0] + _ROMAN[high][0]
            value += _ROMAN[low][1] - _ROMAN[high][1]
        else:
            text += (_ROMAN[at - 1][0] if digit > 4 else "") + _ROMAN[at][0] * (digit % 5)
            value %= _ROMAN[at][1]
    return text


# -- sums ------------------------------------------------------------------------------------------


def total(args: tuple[Any, ...]) -> Any:
    """SUM: numbers, durations or a date with durations."""
    amount: Any = 0
    other: Any = None
    form: Any = None
    fades = False
    for value, from_range in each(args):
        kind = type(value)
        if kind is int or kind is Decimal:
            amount += value
            fades = True
        elif value is None:
            continue
        elif isinstance(value, CalcError):
            raise value
        else:
            bare = v.bare(value)
            kind = type(bare)
            if kind is bool and not from_range:
                raise CalcError("a number is needed")
            if kind is str and not from_range:
                bare = value = _amount(bare)
                kind = type(bare)
            if kind in v.NUMBERS:
                amount += _exact(bare)
                if kind is not type(value) and type(value) is not Money:
                    form = _MIXED if form is _MIXED else v.merged(form, value.format)
                    form = form or _MIXED
            elif v.kind_of(bare) in ("date", "duration"):
                other = value if other is None else v.add(other, value)
    if other is None:
        return v.with_format(v.checked(amount), None if form is _MIXED else form, fades)
    if amount and v.kind_of(v.bare(other)) == "duration":
        raise CalcError("numbers and durations cannot be added")
    return v.add(other, amount) if amount else other


def _amount(text: str) -> Any:
    try:
        return v.from_text(text)
    except CalcError:
        return 0


@function("SUM", 1)
def sum_(*args: Any) -> Any:
    return total(args)


@function("PRODUCT", 1)
def product(*args: Any) -> Any:
    result, found = 1, False
    for value, from_range in each(args):
        if isinstance(value, CalcError):
            raise value
        bare = v.bare(value)
        kind = v.kind_of(bare)
        if kind == "blank" or (from_range and kind not in ("number", "duration", "date")):
            continue
        if kind in ("truth", "date"):
            raise CalcError("a number is needed")
        result, found = v.multiply(result, value), True
    return result if found else 0


@function("SUMSQ", 1)
def sumsq(*args: Any) -> Any:
    form = None
    for value, _ in each(args):
        if v.kind_of(v.bare(value)) in ("date", "duration"):
            raise CalcError("a number is needed")
        form = v.merged(form, v.format_of(value))
    return v.with_format(sum(x * x for x in numbers_in(args)), form, fades=True)


def pairs(a: Any, b: Any) -> list[tuple[Any, Any]]:
    """Places where both ranges hold a number."""
    a, b = array_of(a), array_of(b)
    if a.height * a.width != b.height * b.width:
        raise CalcError("both ranges must have the same size")
    found = []
    for left, right in zip(a, b, strict=True):
        for value in (left, right):
            if isinstance(value, CalcError):
                raise value
        left, right = v.bare(left), v.bare(right)
        if type(left) in v.NUMBERS and type(right) in v.NUMBERS:
            found.append((_exact(left), _exact(right)))
    return found


function("SUMX2MY2", 2, 2)(lambda a, b: sum(x * x - y * y for x, y in pairs(a, b)))
function("SUMX2PY2", 2, 2)(lambda a, b: sum(x * x + y * y for x, y in pairs(a, b)))
function("SUMXMY2", 2, 2)(lambda a, b: sum((x - y) ** 2 for x, y in pairs(a, b)))


@function("SUMPRODUCT", 1)
def sumproduct(*args: Any) -> Any:
    arrays = [array_of(arg) for arg in args]
    if len({(a.height, a.width) for a in arrays}) > 1:
        raise CalcError("all ranges must have the same size")
    if len(arrays) == 1:
        return total((arrays[0],))
    result, form = 0, None
    for items in zip(*arrays, strict=True):
        part = 1
        for item in items:
            if isinstance(item, CalcError):
                raise item
            form, item = form or v.format_of(item), v.bare(item)
            part *= _exact(number(item)) if v.kind_of(item) in ("number", "duration") else 0
        result += part
    return result if isinstance(form, v.Duration) else v.with_format(result, form, fades=True)


@function("SERIESSUM", 4, 4)
def seriessum(x: Any, first: Any, step: Any, coefficients: Any) -> Any:
    if isinstance(v.format_of(single(value_of(x))), v.Currency):
        raise CalcError("a number is needed, not an amount of money")
    x, first, step = one(x, number), one(first, number), one(step, number)
    return sum(c * _exact(x) ** (_exact(first) + i * _exact(step)) for i, c in enumerate(numbers_in((coefficients,))))


@function("POLYNOMIAL", 2, 2)
def polynomial(x: Any, coefficients: Any) -> Any:
    result, x = 0, _exact(one(x, number))
    for c in numbers_in((coefficients,)):
        result = result * x + c
    return result


# -- random numbers ----------------------------------------------------------------------------------


function("RAND", 0, 0)(random.random)


@scalar("RANDBETWEEN", number, number)
def randbetween(low: Any, high: Any) -> int:
    low, high = math.ceil(low), math.floor(high)
    if low > high:
        raise CalcError("the first limit must not be larger")
    return random.randint(low, high)


@function("RANDARRAY", 0, 5)
def randarray(rows: Any = 1, columns: Any = 1, low: Any = 0, high: Any = 1, wholes: Any = False) -> Array:
    height, width = one(rows, whole, 1), one(columns, whole, 1)
    low, high = one(low, real, 0.0), one(high, real, 1.0)
    if height < 1 or width < 1 or low > high:
        raise CalcError("RANDARRAY needs a size and limits in order")
    make = (lambda: random.randint(math.ceil(low), math.floor(high))) if one(wholes, truth, False) else (
        lambda: random.uniform(low, high)
    )  # fmt: skip
    return Array([[make() for _ in range(width)] for _ in range(height)])


# -- matrices ------------------------------------------------------------------------------------------


def matrix(value: Any) -> list[Decimals]:
    rows = []
    for row in array_of(value).rows:
        for item in row:
            if isinstance(item, CalcError):
                raise item
            if type(v.bare(item)) not in v.NUMBERS:
                raise CalcError("a matrix holds numbers only")
        rows.append([Decimal(_exact(v.bare(item))) for item in row])
    return rows


def _square(value: Any) -> list[Decimals]:
    rows = matrix(value)
    if any(len(row) != len(rows) for row in rows):
        raise CalcError("a matrix with as many rows as columns is needed")
    return rows


def solve(left: list[Decimals], right: list[Decimals]) -> tuple[list[Decimals], Decimal]:
    """Solve left · X = right. Return X and the determinant of left."""
    size, determinant = len(left), Decimal(1)
    rows = [[*a, *b] for a, b in zip(left, right, strict=True)]
    for at in range(size):
        best = max(range(at, size), key=lambda r: abs(rows[r][at]))
        if abs(rows[best][at]) < Decimal("1e-25"):
            return [], Decimal(0)
        if best != at:
            rows[at], rows[best] = rows[best], rows[at]
            determinant = -determinant
        pivot = rows[at][at]
        determinant *= pivot
        rows[at] = [x / pivot for x in rows[at]]
        for r in range(size):
            factor = rows[r][at]
            if r != at and factor:
                rows[r] = [x - factor * y for x, y in zip(rows[r], rows[at], strict=True)]
    return [row[size:] for row in rows], determinant


def unit(size: int) -> list[Decimals]:
    return [[Decimal(int(r == c)) for c in range(size)] for r in range(size)]


@function("MDETERM", 1, 1)
def mdeterm(value: Any) -> Any:
    rows = _square(value)
    return solve(rows, [[] for _ in rows])[1]


@function("MINVERSE", 1, 1)
def minverse(value: Any) -> Array:
    rows = _square(value)
    found, determinant = solve(rows, unit(len(rows)))
    if not determinant:
        raise CalcError("the matrix has no inverse")
    return Array(found)  # type: ignore[arg-type]


@function("MMULT", 2, 2)
def mmult(a: Any, b: Any) -> Array:
    left, right = matrix(a), matrix(b)
    if len(left[0]) != len(right):
        raise CalcError("the first matrix needs as many columns as the second has rows")
    columns = list(zip(*right, strict=True))
    return Array([[sum(x * y for x, y in zip(row, col, strict=True)) for col in columns] for row in left])


@function("MUNIT", 1, 1)
def munit(size: Any) -> Array:
    size = one(size, whole)
    if size < 1:
        raise CalcError("the size must be at least 1")
    return Array(unit(size))  # type: ignore[arg-type]
