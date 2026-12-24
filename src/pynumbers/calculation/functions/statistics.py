"""Counts, averages, spread, correlation and distributions."""

from __future__ import annotations

import datetime as dt
import math
from collections import Counter
from collections.abc import Callable
from contextlib import suppress
from decimal import Decimal
from typing import Any

from .. import values as v
from ..scope import Reference, array_of, each, value_of
from ..values import OMITTED, Array, CalcError, broadcast
from . import distributions as d
from .criteria import where
from .maths import numbers_in, pairs, product, round_half, solve, total
from .registry import Optional, function, number, one, real, scalar, truth, whole

_ORIGIN = dt.datetime(2001, 1, 1)


class Sample:
    """Values of one kind — numbers, dates or durations — as numbers."""

    def __init__(self, args: tuple[Any, ...], *, with_text: bool = False) -> None:
        self.values: list[Any] = []
        self.forms: list[Any] = []
        self.kind = ""
        self.form: Any = None
        for value, from_range in each(args):
            if isinstance(value, CalcError):
                raise value
            form = None if type(value) is v.Money else v.format_of(value)
            value = v.bare(value)
            kind = v.kind_of(value)
            if kind == "blank":
                continue
            if kind in ("text", "truth"):
                if from_range and not with_text:
                    continue
                if kind == "text" and not from_range:
                    value = v.from_text(value)
                    kind = v.kind_of(value)
                elif kind == "text":
                    kind, value = "number", 0
                elif not with_text:
                    raise CalcError("a number is needed")
                else:
                    kind, value = "number", int(value)
            if self.kind and kind != self.kind:
                raise CalcError("numbers, dates and durations cannot be mixed")
            self.kind = kind
            if form is not None:
                self.form = v.merged(self.form, form) if kind == "number" else self.form or form
            if kind == "date":
                value = v.seconds_of(value - _ORIGIN)
            elif kind == "duration":
                value = v.seconds_of(value)
            self.values.append(v.exact(value))
            self.forms.append(form)

    def pick(self, choose: Callable[[list[Any]], Any]) -> Any:
        """Give back one of the values, such as the largest, with its own format."""
        value = choose(self.values)
        self.form = self.forms[self.values.index(value)]
        return self.back(value)

    def back(self, value: Any) -> Any:
        """Turn a number, such as the average, into the kind of the values."""
        if self.kind == "date":
            value = _ORIGIN + v.duration_of(value)
        elif self.kind == "duration":
            value = v.duration_of(value)
        return v.with_format(value, self.form)

    def width(self, value: Any) -> Any:
        """Turn a distance between values into a number or a duration."""
        return v.duration_of(value) if self.kind in ("date", "duration") else v.with_format(value, self.form)

    def need(self, least: int = 1) -> Sample:
        if len(self.values) < least:
            raise CalcError("there are not enough values")
        return self


def _mean(values: list[Any]) -> Any:
    return Decimal(sum(values)) / len(values)


def _squares(values: list[Any]) -> Any:
    mean = _mean(values)
    return sum((x - mean) ** 2 for x in values)


def _root(value: Any) -> Any:
    return Decimal(value).sqrt()


# -- averages and extremes ----------------------------------------------------------------------


def average(*args: Any) -> Any:
    sample = Sample(args).need()
    return sample.back(_mean(sample.values))


function("AVERAGE", 1)(average)


@function("AVERAGEA", 1)
def averagea(*args: Any) -> Any:
    sample = Sample(args, with_text=True).need()
    return sample.back(_mean(sample.values))


def _extreme(pick: Callable[..., Any], with_text: bool) -> Callable[..., Any]:
    def run(*args: Any) -> Any:
        sample = Sample(args, with_text=with_text)
        return sample.pick(pick) if sample.values else 0

    return run


largest, smallest = _extreme(max, False), _extreme(min, False)
function("MAX", 1)(largest)
function("MIN", 1)(smallest)
function("MAXA", 1)(_extreme(max, True))
function("MINA", 1)(_extreme(min, True))


@function("MEDIAN", 1)
def median(*args: Any) -> Any:
    sample = Sample(args).need()
    ordered, half = sorted(sample.values), len(sample.values) // 2
    if len(ordered) % 2:
        return sample.pick(lambda _: ordered[half])
    if sample.kind == "number" and sample.forms[sample.values.index(ordered[half - 1])] is None:
        sample.form = None
    return sample.back(Decimal(ordered[half - 1] + ordered[half]) / 2)


def _modes(args: tuple[Any, ...]) -> list[Any]:
    sample = Sample(args).need()
    counts = Counter(sample.values)
    most = max(counts.values())
    if most < 2:
        raise CalcError("no value appears more than once")
    return [sample.pick(lambda _, value=value: value) for value, count in counts.items() if count == most]


function("MODE", 1)(lambda *args: _modes(args)[0])
function("MODE.MULT", 1)(lambda *args: Array([_modes(args)]))


@function("GEOMEAN", 1)
def geomean(*args: Any) -> Any:
    sample = Sample(args).need()
    values = sample.values
    if min(values) <= 0:
        raise CalcError("all values must be positive")
    return sample.back((sum(Decimal(x).ln() for x in values) / len(values)).exp())


@function("HARMEAN", 1)
def harmean(*args: Any) -> Any:
    sample = Sample(args).need()
    values = sample.values
    if min(values) <= 0:
        raise CalcError("all values must be positive")
    return sample.back(len(values) / sum(1 / Decimal(x) for x in values))


# -- counts --------------------------------------------------------------------------------------


@function("COUNT", 1)
def count(*args: Any) -> int:
    found = 0
    for value, from_range in each(args):
        value = v.bare(value)
        kind = "error" if isinstance(value, CalcError) else v.kind_of(value)
        if from_range or value is None:
            found += kind in ("number", "date", "duration")
        elif kind == "text":
            with suppress(CalcError):
                found += v.from_text(value) is not None
        else:
            found += value is not OMITTED
    return found


@function("COUNTA", 1)
def counta(*args: Any) -> int:
    return sum(value is not None and value is not OMITTED for value, _ in each(args))


@function("COUNTBLANK", 1, 1)
def countblank(cells: Any) -> int:
    return sum(value is None or v.bare(value) == "" for value in array_of(cells) if not isinstance(value, CalcError))


# -- spread ------------------------------------------------------------------------------------------


def _spread(names: str, less: int, square_root: bool, with_text: bool = False) -> Callable[..., Any]:
    def run(*args: Any) -> Any:
        sample = Sample(args, with_text=with_text).need(1 + less)
        if not square_root and sample.kind == "duration":
            raise CalcError("durations have no variance")
        variance = _squares(sample.values) / (len(sample.values) - less)
        if square_root:
            return sample.width(_root(variance))
        return variance / 86400**2 if sample.kind == "date" else v.with_format(variance, sample.form, fades=True)

    function(names, 1)(run)
    return run


stdev = _spread("STDEV", 1, True)
stdevp = _spread("STDEVP", 0, True)
var = _spread("VAR", 1, False)
varp = _spread("VARP", 0, False)
_spread("STDEVA", 1, True, True)
_spread("STDEVPA", 0, True, True)
_spread("VARA", 1, False, True)
_spread("VARPA", 0, False, True)


@function("AVEDEV", 1)
def avedev(*args: Any) -> Any:
    sample = Sample(args).need()
    mean = _mean(sample.values)
    return sample.width(sum(abs(x - mean) for x in sample.values) / len(sample.values))


@function("DEVSQ", 1)
def devsq(*args: Any) -> Any:
    sample = Sample(args).need()
    return v.with_format(_squares(sample.values), sample.form, fades=True)


# -- rank ----------------------------------------------------------------------------------------------


def _nth(from_top: bool) -> Callable[[Any, Any], Any]:
    def run(cells: Any, place: Any) -> Any:
        sample = Sample((array_of(cells),)).need()

        def pick(place: Any) -> Any:
            place = math.ceil(v.tidy(place))
            if not 1 <= place <= len(sample.values):
                raise CalcError("there are fewer values")
            return sample.pick(lambda values: sorted(values, reverse=from_top)[place - 1])

        place = value_of(place)
        return place.map(pick) if type(place) is Array else pick(place)

    return run


function("LARGE", 2, 2)(_nth(True))
function("SMALL", 2, 2)(_nth(False))


def _rank(value: Any, cells: Any, ascending: Any) -> tuple[int, int]:
    sample = Sample((array_of(cells),)).need()
    wanted = Sample((one(value),)).values[0]
    same = sample.values.count(wanted)
    if not same:
        raise CalcError("the value is not in the range")
    before = sum(x < wanted if one(ascending, truth, False) else x > wanted for x in sample.values)
    return before + 1, same


function("RANK", 2, 3)(lambda value, cells, up=False: _rank(value, cells, up)[0])


@function("RANK.AVG", 2, 3)
def rank_avg(value: Any, cells: Any, up: Any = False) -> Any:
    first, same = _rank(value, cells, up)
    return first + Decimal(same - 1) / 2


def _at_share(cells: Any, share: Any, outside: bool) -> Any:
    sample = Sample((array_of(cells),)).need()
    ordered, size = sorted(sample.values), len(sample.values)
    place = share * (size + 1) - 1 if outside else share * (size - 1)
    if not 0 <= place <= size - 1:
        raise CalcError("the share is outside the values")
    low = int(place)
    high = min(low + 1, size - 1)
    return sample.back(ordered[low] + (ordered[high] - ordered[low]) * (place - low))


function("PERCENTILE", 2, 2)(lambda cells, share: _at_share(cells, v.exact(one(share, number)), False))
function("PERCENTILE.EXC", 2, 2)(lambda cells, share: _at_share(cells, v.exact(one(share, number)), True))


def _quartile(outside: bool) -> Callable[[Any, Any], Any]:
    def run(cells: Any, part: Any) -> Any:
        part = one(part, whole)
        if not 0 <= part <= 4:
            raise CalcError("a quarter from 0 to 4 is needed")
        return _at_share(cells, Decimal(part) / 4, outside)

    return run


function("QUARTILE", 2, 2)(_quartile(False))
function("QUARTILE.EXC", 2, 2)(_quartile(True))


def _share_of(outside: bool) -> Callable[..., Any]:
    def run(cells: Any, value: Any, digits: Any = 3) -> Any:
        ordered = sorted(Sample((array_of(cells),)).need().values)
        wanted = Sample((one(value),)).values[0]
        if not ordered[0] <= wanted <= ordered[-1]:
            raise CalcError("the value is outside the range")
        low = sum(x < wanted for x in ordered)
        place = Decimal(low)
        if ordered[low] != wanted:
            place = low - 1 + (wanted - ordered[low - 1]) / Decimal(ordered[low] - ordered[low - 1])
        size = len(ordered)
        share = (place + 1) / (size + 1) if outside else place / (size - 1) if size > 1 else Decimal(1)
        return round_half(share, one(digits, whole, 3))

    return run


function("PERCENTRANK", 2, 3)(_share_of(False))
function("PERCENTRANK.EXC", 2, 3)(_share_of(True))


@function("FREQUENCY", 2, 2)
def frequency(cells: Any, limits: Any) -> Array:
    values = Sample((array_of(cells),)).values
    bounds = sorted(Sample((array_of(limits),)).values)
    counts = [0] * (len(bounds) + 1)
    for value in values:
        counts[sum(bound < value for bound in bounds)] += 1
    return Array([[n] for n in counts])


# -- conditions ----------------------------------------------------------------------------------------


def _conditional(name: str, summary: Callable[..., Any], plural: bool, first: bool = True) -> None:
    """Declare SUMIF (values last and optional) or SUMIFS (values first)."""

    def run(*args: Any) -> Any:
        if plural:
            values, rest = (args[0], args[1:]) if first else (None, args)
        else:
            values, rest = (args[2] if len(args) > 2 and args[2] is not OMITTED else args[0]), args[:2]
        if len(rest) % 2:
            raise CalcError(f"{name} needs pairs of a range and a condition")
        ranges = tuple(array_of(cells) for cells in rest[::2])
        source = None if values is None else array_of(values).line
        if len({len(cells.line) for cells in ranges}) > 1 or (source and len(source) != len(ranges[0].line)):
            raise CalcError("all ranges must have the same size")

        def once(*wanted: Any) -> Any:
            kept = where(list(zip(ranges, wanted, strict=True)))
            if source is None:
                return len(kept)
            if plural and not kept and summary is summed:
                return v.multiply(0, next((x for x in source if v.kind_of(v.bare(x)) != "text"), 0))
            return summary(Array([[source[i] for i in kept]]))

        wanted = tuple(value_of(w) for w in rest[1::2])
        return broadcast(once, wanted) if any(type(w) is Array for w in wanted) else once(*wanted)

    function(name, 3 if plural and first else 2, None if plural else 3)(run)


def summed(kept: Array) -> Any:
    return total((kept,))


_conditional("SUMIF", summed, False)
_conditional("AVERAGEIF", average, False)
_conditional("SUMIFS", summed, True)
_conditional("AVERAGEIFS", average, True)
_conditional("MAXIFS", largest, True)
_conditional("MINIFS", smallest, True)
_conditional("COUNTIFS", count, True, first=False)


@function("COUNTIF", 2, 2)
def countif(cells: Any, condition: Any) -> Any:
    values = array_of(cells)

    def once(wanted: Any) -> int:
        return len(where([(values, wanted)]))

    condition = value_of(condition)
    return condition.map(once) if type(condition) is Array else once(condition)


_SUBTOTALS: dict[int, Callable[..., Any]] = {
    1: average, 2: count, 3: counta, 4: largest, 5: smallest, 6: product,
    7: stdev, 8: stdevp, 9: lambda *args: total(args), 10: var, 11: varp,
}  # fmt: skip


@function("SUBTOTAL", 2)
def subtotal(code: Any, *ranges: Any) -> Any:
    """Codes from 101 leave out rows that were hidden by hand; all leave out filtered rows."""
    code = one(code, whole)
    summary = _SUBTOTALS.get(code - 100 if code > 100 else code)
    if summary is None:
        raise CalcError("SUBTOTAL has no such function")
    kept = []
    for cells in ranges:
        if type(cells) is not Reference:
            raise CalcError("SUBTOTAL needs ranges")
        top, left, _, _ = cells.inner()
        hidden = cells.cells.hidden_rows(code > 100)  # type: ignore[attr-defined]
        # Results of other SUBTOTALs do not count again.
        kept += [
            value
            for i, row in enumerate(cells.array().rows, top)
            if i not in hidden
            for j, value in enumerate(row, left)
            if not cells.cells.uses("SUBTOTAL", i, j)  # type: ignore[attr-defined]
        ]
    return summary(Array([kept]))


# -- two samples ------------------------------------------------------------------------------------------


def _products(a: Any, b: Any) -> tuple[int, Any, Any, Any, Any, Any]:
    """Return count, means and sums of squares: n, mean a, mean b, S_aa, S_bb, S_ab."""
    found = pairs(a, b)
    if not found:
        raise CalcError("there are no pairs of numbers")
    left, right = [x for x, _ in found], [y for _, y in found]
    mean_a, mean_b = _mean(left), _mean(right)
    both = sum((x - mean_a) * (y - mean_b) for x, y in found)
    return len(found), mean_a, mean_b, _squares(left), _squares(right), both


def _over(top: Any, bottom: Any) -> Any:
    if not bottom:
        raise CalcError("division by zero")
    return Decimal(top) / bottom


@function("CORREL PEARSON", 2, 2)
def correl(a: Any, b: Any) -> Any:
    _, _, _, aa, bb, ab = _products(a, b)
    return _over(ab, _root(aa * bb))


function("RSQ", 2, 2)(lambda a, b: correl(a, b) ** 2)


@function("COVAR", 2, 2)
def covar(a: Any, b: Any) -> Any:
    n, *_, ab = _products(a, b)
    return ab / n


@function("COVARIANCE.S", 2, 2)
def covariance_s(a: Any, b: Any) -> Any:
    n, *_, ab = _products(a, b)
    return _over(ab, n - 1)


def _line(y: Any, x: Any) -> tuple[Any, Any]:
    _, mean_y, mean_x, _, xx, xy = _products(y, x)
    slope = _over(xy, xx)
    return slope, mean_y - slope * mean_x


function("SLOPE", 2, 2)(lambda y, x: _line(y, x)[0])
function("INTERCEPT", 2, 2)(lambda y, x: _line(y, x)[1])


@function("FORECAST", 3, 3)
def forecast(at: Any, y: Any, x: Any) -> Any:
    slope, start = _line(y, x)
    form = next((v.format_of(value) for value in array_of(y) if v.format_of(value)), None)
    return v.with_format(start + slope * v.exact(one(at, number)), form)


@function("LINEST", 1, 4)
def linest(y: Any, x: Any = OMITTED, with_start: Any = True, stats: Any = False) -> Array:
    ys = numbers_in((array_of(y),))
    if x is OMITTED:
        columns = [[Decimal(i + 1) for i in range(len(ys))]]
    else:
        block = array_of(x)
        table = block.rows if block.height == len(ys) else [list(row) for row in zip(*block.rows, strict=True)]
        if len(table) != len(ys):
            raise CalcError("both ranges must have the same size")
        columns = [[Decimal(v.exact(number(row[c]))) for row in table] for c in range(len(table[0]))]
    keep_start = one(with_start, truth, True)
    basis = columns[::-1] + ([[Decimal(1)] * len(ys)] if keep_start else [])
    normal = [[sum(a * b for a, b in zip(p, q, strict=True)) for q in basis] for p in basis]
    right = [[sum(a * b for a, b in zip(p, ys, strict=True))] for p in basis]
    size = len(basis)
    joined = [r + [Decimal(int(i == j)) for j in range(size)] for i, r in enumerate(right)]
    found, determinant = solve(normal, joined)  # type: ignore[arg-type]
    if not determinant:
        raise CalcError("the values do not define a line")
    factors = [row[0] for row in found]
    line = factors + ([] if keep_start else [Decimal(0)])
    if not one(stats, truth, False):
        return Array([line])
    fitted = [sum(f * column[i] for f, column in zip(factors, basis, strict=True)) for i in range(len(ys))]
    rest = sum((a - b) ** 2 for a, b in zip(ys, fitted, strict=True))
    whole_sum = _squares(ys) if keep_start else sum(a * a for a in ys)
    freedom, terms = len(ys) - size, len(columns)
    noise = _over(rest, freedom)
    errors: list[Any] = [_root(noise * found[i][i + 1]) for i in range(size)]
    gap = [CalcError("no value")] * (len(line) - 2)
    f = _over((whole_sum - rest) / terms, noise)
    return Array([
        line,
        errors + ([] if keep_start else [CalcError("no value")]),
        [_over(whole_sum - rest, whole_sum), _root(noise), *gap],
        [f, freedom, *gap],
        [whole_sum - rest, rest, *gap],
    ])  # fmt: skip


@function("PROB", 3, 4)
def prob(values: Any, shares: Any, low: Any, high: Any = OMITTED) -> Any:
    found = pairs(values, shares)
    if abs(sum(p for _, p in found) - 1) > Decimal("1e-9") or any(not 0 <= p <= 1 for _, p in found):
        raise CalcError("the probabilities must add up to 1")
    low = v.exact(one(low, number))
    high = v.exact(one(high, number, low))
    return sum(p for x, p in found if low <= x <= high)


# -- distributions -----------------------------------------------------------------------------------------


def _need(holds: bool) -> None:
    if not holds:
        raise CalcError("an argument is out of bounds")


@scalar("NORMDIST", real, real, real, Optional(truth, True))
def normdist(x: float, mean: float, spread: float, summed: bool) -> float:
    _need(spread > 0)
    z = (x - mean) / spread
    return d.NORMAL.cdf(z) if summed else d.NORMAL.pdf(z) / spread


scalar("NORMSDIST", real)(lambda x: d.NORMAL.cdf(x))
scalar("PHI", real)(lambda x: d.NORMAL.pdf(x))


def _normal_at(share: float) -> float:
    _need(0 < share < 1)
    return d.NORMAL.inv_cdf(share)


scalar("NORMSINV", real)(_normal_at)


@scalar("NORMINV", real, real, real)
def norminv(share: float, mean: float, spread: float) -> float:
    _need(spread > 0)
    return mean + spread * _normal_at(share)


@scalar("LOGNORMDIST", real, real, real)
def lognormdist(x: float, mean: float, spread: float) -> float:
    _need(x > 0 and spread > 0)
    return d.NORMAL.cdf((math.log(x) - mean) / spread)


@scalar("LOGINV", real, real, real)
def loginv(share: float, mean: float, spread: float) -> float:
    _need(spread > 0)
    return math.exp(mean + spread * _normal_at(share))


@scalar("STANDARDIZE", number, number, number)
def standardize(x: Any, mean: Any, spread: Any) -> Any:
    _need(spread > 0)
    return Decimal(v.exact(x) - v.exact(mean)) / v.exact(spread)


scalar("FISHER", real)(lambda x: _need(-1 < x < 1) or math.atanh(x))
scalar("FISHERINV", real)(math.tanh)


@scalar("CONFIDENCE", real, real, whole)
def confidence(alpha: float, spread: float, size: int) -> float:
    _need(0 < alpha < 1 and spread > 0 and size > 0)
    return d.NORMAL.inv_cdf(1 - alpha / 2) * spread / math.sqrt(size)


def _student_at(alpha: float, freedom: float) -> float:
    """The t with ``alpha`` in both tails together."""
    _need(0 < alpha <= 1 and freedom >= 1)
    return d.inverse(lambda t: 1 - 2 * d.student(t, freedom), 1 - alpha, 0, 1)


@scalar("CONFIDENCE.T", real, real, whole)
def confidence_t(alpha: float, spread: float, size: int) -> float:
    _need(0 < alpha < 1 and spread > 0 and size > 1)
    return _student_at(alpha, size - 1) * spread / math.sqrt(size)


scalar("TINV", real, whole)(_student_at)


@scalar("TDIST", real, whole, whole)
def tdist(x: float, freedom: int, tails: int) -> float:
    _need(x >= 0 and freedom >= 1 and tails in (1, 2))
    return tails * d.student(x, freedom)


@scalar("BETADIST", real, real, real, Optional(real, 0.0), Optional(real, 1.0))
def betadist(x: float, a: float, b: float, low: float, high: float) -> Any:
    _need(a > 0 and b > 0 and low <= x <= high and low < high)
    share = (x - low) / (high - low)
    if a == int(a) and b == int(b) and a + b < 200:
        # For whole numbers it is a binomial sum, which decimals give exactly.
        size = int(a + b) - 1
        return sum(_binomial(i, size, share) for i in range(int(a), size + 1))
    return d.beta_part(share, a, b)


@scalar("BETAINV", real, real, real, Optional(real, 0.0), Optional(real, 1.0))
def betainv(share: float, a: float, b: float, low: float, high: float) -> float:
    _need(0 < share < 1 and a > 0 and b > 0 and low < high)
    return low + (high - low) * d.inverse(lambda x: d.beta_part(x, a, b), share, 0, 1)


def _binomial(k: int, n: int, p: float) -> Any:
    share = v.decimal(p)
    return math.comb(n, k) * _to_the(share, k) * _to_the(1 - share, n - k)


def _to_the(base: Decimal, exponent: int) -> Decimal:
    return base**exponent if exponent else Decimal(1)


@scalar("BINOMDIST", whole, whole, real, Optional(truth, True))
def binomdist(k: int, n: int, p: float, summed: bool) -> Any:
    _need(0 <= k <= n and 0 <= p <= 1)
    return sum(_binomial(i, n, p) for i in range(k + 1)) if summed else _binomial(k, n, p)


@scalar("CRITBINOM", whole, real, real)
def critbinom(n: int, p: float, alpha: float) -> int:
    _need(n >= 0 and 0 <= p <= 1 and 0 <= alpha <= 1)
    k, share = 0, _binomial(0, n, p)
    while share < alpha and k < n:
        k += 1
        share += _binomial(k, n, p)
    return k


@scalar("NEGBINOMDIST", whole, whole, real)
def negbinomdist(failures: int, successes: int, p: float) -> float:
    _need(failures >= 0 and successes >= 1 and 0 < p < 1)
    return math.comb(failures + successes - 1, failures) * p**successes * (1 - p) ** failures


def _chi(x: float, freedom: float) -> float:
    return 1 - d.gamma_part(freedom / 2, x / 2)


@scalar("CHIDIST", real, whole)
def chidist(x: float, freedom: int) -> float:
    _need(x >= 0 and freedom >= 1)
    return _chi(x, freedom)


@scalar("CHIINV", real, whole)
def chiinv(share: float, freedom: int) -> float:
    _need(0 < share <= 1 and freedom >= 1)
    return d.inverse(lambda x: d.gamma_part(freedom / 2, x / 2), 1 - share, 0, float(freedom))


@function("CHITEST", 2, 2)
def chitest(actual: Any, expected: Any) -> float:
    size = array_of(actual)
    amount = math.fsum(float((a - e) ** 2) / float(e) for a, e in pairs(actual, expected))
    alone = 1 in (size.height, size.width)
    return _chi(amount, size.height * size.width - 1 if alone else (size.height - 1) * (size.width - 1))


@scalar("EXPONDIST", real, real, Optional(truth, True))
def expondist(x: float, rate: float, summed: bool) -> float:
    _need(x >= 0 and rate > 0)
    return -math.expm1(-rate * x) if summed else rate * math.exp(-rate * x)


@scalar("FDIST", real, whole, whole)
def fdist(x: float, a: int, b: int) -> float:
    _need(x >= 0 and a >= 1 and b >= 1)
    return d.fisher_f(x, a, b)


@scalar("FINV", real, whole, whole)
def finv(share: float, a: int, b: int) -> float:
    _need(0 < share <= 1 and a >= 1 and b >= 1)
    return d.inverse(lambda x: 1 - d.fisher_f(x, a, b), 1 - share, 0, 1)


@scalar("GAMMA", real)
def gamma(x: float) -> float:
    try:
        return math.gamma(x)
    except (ValueError, OverflowError):
        raise CalcError("GAMMA has no value there") from None


scalar("GAMMALN", real)(lambda x: _need(x > 0) or math.lgamma(x))


@scalar("GAMMADIST", real, real, real, Optional(truth, True))
def gammadist(x: float, a: float, b: float, summed: bool) -> float:
    _need(x >= 0 and a > 0 and b > 0)
    if summed:
        return d.gamma_part(a, x / b)
    if x == 0:
        return 1 / b if a == 1 else 0.0
    return math.exp((a - 1) * math.log(x) - x / b - a * math.log(b) - math.lgamma(a))


@scalar("GAMMAINV", real, real, real)
def gammainv(share: float, a: float, b: float) -> float:
    _need(0 < share < 1 and a > 0 and b > 0)
    return b * d.inverse(lambda x: d.gamma_part(a, x), share, 0, a)


@scalar("POISSON", whole, real, Optional(truth, True))
def poisson(k: int, mean: float, summed: bool) -> float:
    _need(k >= 0 and mean >= 0)
    if not mean:
        return float(summed or not k)
    if summed:
        return 1 - d.gamma_part(k + 1, mean)
    return math.exp(k * math.log(mean) - mean - math.lgamma(k + 1))


@scalar("WEIBULL", real, real, real, Optional(truth, True))
def weibull(x: float, a: float, b: float, summed: bool) -> float:
    _need(x >= 0 and a > 0 and b > 0)
    power = (x / b) ** a
    return -math.expm1(-power) if summed else a / b * (x / b) ** (a - 1) * math.exp(-power)


@function("ZTEST", 2, 3)
def ztest(cells: Any, value: Any, spread: Any = OMITTED) -> float:
    values = Sample((array_of(cells),)).need(2).values
    known = one(spread, real, None)
    deviation = known if known is not None else math.sqrt(_squares(values) / (len(values) - 1))
    _need(deviation > 0)
    return d.NORMAL.cdf(-(float(_mean(values)) - one(value, real)) / (deviation / math.sqrt(len(values))))


@function("TTEST", 4, 4)
def ttest(a: Any, b: Any, tails: Any, kind: Any) -> float:
    tails, kind = one(tails, whole), one(kind, whole)
    _need(tails in (1, 2) and kind in (1, 2, 3))
    if kind == 1:
        gaps = [x - y for x, y in pairs(a, b)]
        _need(len(gaps) > 1)
        freedom: float = len(gaps) - 1
        t = float(_mean(gaps)) / math.sqrt(_squares(gaps) / freedom / len(gaps))  # type: ignore[arg-type]
    else:
        left, right = (Sample((array_of(cells),)).need(2).values for cells in (a, b))
        n, m = len(left), len(right)
        apart = float(_mean(left) - _mean(right))
        if kind == 2:
            freedom = n + m - 2
            t = apart / math.sqrt(float(_squares(left) + _squares(right)) / freedom * (1 / n + 1 / m))
        else:
            p, q = float(_squares(left)) / (n - 1) / n, float(_squares(right)) / (m - 1) / m
            freedom = (p + q) ** 2 / (p * p / (n - 1) + q * q / (m - 1))
            t = apart / math.sqrt(p + q)
    return tails * d.student(abs(t), freedom)


@scalar("ERF", real, Optional(real, None))
def erf(low: float, high: float | None) -> float:
    return math.erf(low) if high is None else math.erf(high) - math.erf(low)


scalar("ERFC", real)(math.erfc)


@scalar("BESSELJ", real, whole)
def besselj(x: float, n: int) -> float:
    _need(n >= 0)
    return d.bessel_j(x, n) if x else float(not n)


@scalar("BESSELY", real, whole)
def bessely(x: float, n: int) -> float:
    _need(n >= 0 and x > 0)
    return d.bessel_y(x, n)
