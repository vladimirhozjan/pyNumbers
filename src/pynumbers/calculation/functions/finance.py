"""Loans, investments, depreciation and bonds."""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable
from itertools import pairwise
from typing import Any

from ...formats import Percentage
from ..scope import array_of
from ..values import CalcError, Shown
from .dates import day_of, days_360, month_length, move_months, year_share
from .maths import numbers_in
from .registry import Optional, function, one, real, scalar, truth, whole


def _need(holds: bool) -> None:
    if not holds:
        raise CalcError("an argument is out of bounds")


def _share(value: float) -> Shown:
    return Shown(value, Percentage())


# -- loans ------------------------------------------------------------------------------------


def _growth(rate: float, periods: float) -> float:
    try:
        return (1 + rate) ** periods
    except (OverflowError, ZeroDivisionError):
        raise CalcError("the number is too large") from None


def future(rate: float, periods: float, payment: float, present: float, due: int) -> float:
    if rate == 0:
        return -(present + payment * periods)
    growth = _growth(rate, periods)
    return -(present * growth + payment * (1 + rate * due) * (growth - 1) / rate)


def payment(rate: float, periods: float, present: float, end: float, due: int) -> float:
    _need(periods != 0)
    if rate == 0:
        return -(present + end) / periods
    growth = _growth(rate, periods)
    return -(present * growth + end) * rate / ((1 + rate * due) * (growth - 1))


def _interest(rate: float, period: float, periods: float, present: float, end: float, due: int) -> float:
    _need(1 <= period <= periods)
    if due and period == 1:
        return 0.0
    paid = payment(rate, periods, present, end, due)
    rest = future(rate, period - 1, paid, present, due)
    return rest * rate / (1 + rate) if due else rest * rate


def _due(value: Any) -> int:
    return int(bool(whole(value)))


scalar("FV", real, real, real, Optional(real, 0.0), Optional(_due, 0))(future)
scalar("PMT", real, real, real, Optional(real, 0.0), Optional(_due, 0))(payment)
scalar("IPMT", real, real, real, real, Optional(real, 0.0), Optional(_due, 0))(_interest)


@scalar("PPMT", real, real, real, real, Optional(real, 0.0), Optional(_due, 0))
def ppmt(rate: float, period: float, periods: float, present: float, end: float, due: int) -> float:
    return payment(rate, periods, present, end, due) - _interest(rate, period, periods, present, end, due)


@scalar("PV", real, real, real, Optional(real, 0.0), Optional(_due, 0))
def pv(rate: float, periods: float, paid: float, end: float, due: int) -> float:
    if rate == 0:
        return -(end + paid * periods)
    growth = _growth(rate, periods)
    return -(end + paid * (1 + rate * due) * (growth - 1) / rate) / growth


@scalar("NPER", real, real, real, Optional(real, 0.0), Optional(_due, 0))
def nper(rate: float, paid: float, present: float, end: float, due: int) -> float:
    if rate == 0:
        _need(paid != 0)
        return -(present + end) / paid
    flow = paid * (1 + rate * due) / rate
    share = (flow - end) / (flow + present) if flow + present else 0
    _need(share > 0 and rate > -1)
    return math.log(share) / math.log1p(rate)


@scalar("ISPMT", real, real, real, real)
def ispmt(rate: float, period: float, periods: float, present: float) -> float:
    _need(periods != 0)
    return -present * rate * (1 - period / periods)


def _summed(name: str, part: Callable[..., float]) -> None:
    @scalar(name, real, real, real, whole, whole, Optional(_due, 0))
    def run(rate: float, periods: float, present: float, first: int, last: int, due: int) -> float:
        _need(rate > 0 and periods > 0 and present > 0 and 1 <= first <= last <= periods)
        return math.fsum(part(rate, i, periods, present, 0.0, due) for i in range(first, last + 1))


_summed("CUMIPMT", _interest)
_summed("CUMPRINC", ppmt)


def _root(f: Callable[[float], float], guess: float) -> float:
    """Find a rate where f is 0: Newton's method first, then a search for a change of sign."""
    x = guess
    for _ in range(100):
        try:
            y = f(x)
            step = max(abs(x), 1e-3) * 1e-6
            slope = (f(x + step) - f(x - step)) / (2 * step)
            if not slope or not math.isfinite(y):
                break
            new = x - y / slope
        except (CalcError, ZeroDivisionError, OverflowError):
            break
        if new <= -1 or not math.isfinite(new):
            break
        if abs(new - x) <= 1e-15 * max(1, abs(new)):
            return new
        x = new
    points = [-0.999999, -0.99, -0.9, -0.75, -0.5, -0.25, -0.1, 0.0, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 100, 1000]
    known = []
    for p in points:
        try:
            known.append((p, f(p)))
        except (CalcError, ZeroDivisionError, OverflowError):
            continue
    for (a, y_a), (b, y_b) in pairwise(known):
        if y_a == 0:
            return a
        if (y_a < 0) != (y_b < 0):
            for _ in range(200):
                middle = (a + b) / 2
                y = f(middle)
                if (y < 0) == (y_a < 0):
                    a = middle
                else:
                    b = middle
            return (a + b) / 2
    raise CalcError("no rate fits these payments")


@scalar("RATE", real, real, real, Optional(real, 0.0), Optional(_due, 0), Optional(real, 0.1))
def rate_(periods: float, paid: float, present: float, end: float, due: int, guess: float) -> Shown:
    _need(periods > 0)
    return _share(_root(lambda r: future(r, periods, paid, present, due) - end, guess))


def _flows(cells: Any) -> list[float]:
    found = [float(x) for x in numbers_in((array_of(cells),))]
    _need(any(x > 0 for x in found) and any(x < 0 for x in found))
    return found


def _worth(rate: float, flows: list[float]) -> float:
    _need(rate > -1)
    total = 0.0
    for flow in reversed(flows):
        total = total / (1 + rate) + flow
    return total


@function("IRR", 1, 2)
def irr(cells: Any, guess: Any = 0.1) -> Shown:
    flows = _flows(cells)
    return _share(_root(lambda r: _worth(r, flows), one(guess, real, 0.1)))


@function("NPV", 2)
def npv(rate: Any, *flows: Any) -> float:
    rate = one(rate, real)
    _need(rate != -1)
    return math.fsum(float(x) / _growth(rate, i) for i, x in enumerate(numbers_in(flows), 1))


@function("MIRR", 3, 3)
def mirr(cells: Any, finance: Any, reinvest: Any) -> Shown:
    flows, finance, reinvest = _flows(cells), one(finance, real), one(reinvest, real)
    n = len(flows) - 1
    gained = sum(x * _growth(reinvest, n - i) for i, x in enumerate(flows) if x > 0)
    spent = -sum(x / _growth(finance, i) for i, x in enumerate(flows) if x < 0)
    return _share((gained / spent) ** (1 / n) - 1)


def _dated(flows: Any, days: Any) -> list[tuple[float, float]]:
    amounts, when = list(array_of(flows)), list(array_of(days))
    if len(amounts) != len(when):
        raise CalcError("there must be one date for each payment")
    start = day_of(when[0])
    return [(real(x), (day_of(d) - start).days / 365) for x, d in zip(amounts, when, strict=True)]


@function("XNPV", 3, 3)
def xnpv(rate: Any, flows: Any, days: Any) -> float:
    rate = one(rate, real)
    return math.fsum(x / _growth(rate, years) for x, years in _dated(flows, days))


@function("XIRR", 2, 3)
def xirr(flows: Any, days: Any, guess: Any = 0.1) -> Shown:
    found = _dated(flows, days)
    _need(any(x > 0 for x, _ in found) and any(x < 0 for x, _ in found))
    return _share(_root(lambda r: math.fsum(x / _growth(r, years) for x, years in found), one(guess, real, 0.1)))


@scalar("EFFECT", real, whole)
def effect(rate: float, periods: int) -> Shown:
    _need(rate > 0 and periods >= 1)
    return _share(math.expm1(periods * math.log1p(rate / periods)))


@scalar("NOMINAL", real, whole)
def nominal(rate: float, periods: int) -> Shown:
    _need(rate > 0 and periods >= 1)
    return _share(periods * math.expm1(math.log1p(rate) / periods))


# -- depreciation ----------------------------------------------------------------------------------


@scalar("SLN", real, real, real)
def sln(cost: float, salvage: float, life: float) -> float:
    _need(life > 0)
    return (cost - salvage) / life


@scalar("SYD", real, real, real, real)
def syd(cost: float, salvage: float, life: float, period: float) -> float:
    _need(life > 0 and 1 <= period <= life)
    return (cost - salvage) * (life - period + 1) * 2 / (life * (life + 1))


@scalar("DB", real, real, whole, whole, Optional(whole, 12))
def db(cost: float, salvage: float, life: int, period: int, months: int) -> float:
    if not cost:
        return 0
    _need(cost > 0 and salvage >= 0 and life > 0 and 1 <= months <= 12 and 1 <= period <= life + (months < 12))
    rate = round(1 - (salvage / cost) ** (1 / life), 3)
    done = lost = cost * rate * months / 12
    for i in range(2, period + 1):
        lost = (cost - done) * rate * ((12 - months) / 12 if i == life + 1 else 1)
        done += lost
    return lost


def _declining(cost: float, salvage: float, life: float, period: float, factor: float) -> float:
    rate = min(factor / life, 1)
    before = cost * (1 - rate) ** (period - 1)
    return max(min(before * rate, before - salvage), 0)


@scalar("DDB", real, real, real, real, Optional(real, 2.0))
def ddb(cost: float, salvage: float, life: float, period: float, factor: float) -> float:
    _need(cost >= 0 and salvage >= 0 and life > 0 and 1 <= period <= life and factor > 0)
    return _declining(cost, salvage, life, period, factor)


@scalar("VDB", real, real, real, real, real, Optional(real, 2.0), Optional(truth, False))
def vdb(cost: float, salvage: float, life: float, start: float, end: float, factor: float, no_switch: bool) -> float:
    _need(cost >= 0 and salvage >= 0 and 0 <= start <= end <= life and life > 0 and factor >= 0)
    if cost < salvage:
        return (cost - salvage) * (start == 0 and end > 0)

    def lost_until(end: float) -> float:
        """Depreciation from the beginning; a part of a period counts by its length."""
        lost = 0.0
        for period in range(math.ceil(end)):
            length = min(end - period, 1)
            declining = min((cost - lost) * min(factor / life, 1), max(cost - lost - salvage, 0))
            straight = 0 if no_switch else (cost - lost - salvage) / (life - period)
            lost += max(declining, straight) * length
        return lost

    return lost_until(end) - lost_until(start)


# -- bonds ---------------------------------------------------------------------------------------------


def _frequency(value: Any) -> int:
    value = whole(value)
    _need(value in (1, 2, 4))
    return value


def _basis(value: Any) -> int:
    value = whole(value)
    _need(0 <= value <= 4)
    return value


_BASIS = Optional(_basis, 0)
_COUPONS = (day_of, day_of, _frequency, _BASIS)


def _coupons(settle: dt.datetime, maturity: dt.datetime, frequency: int) -> tuple[dt.datetime, dt.datetime, int]:
    """Return the coupon dates around the settlement and how many coupons are left."""
    _need(settle < maturity)
    months, at_end = 12 // frequency, maturity.day == month_length(maturity)

    def coupon(back: int) -> dt.datetime:
        day = move_months(maturity, -back * months)
        return day.replace(day=month_length(day)) if at_end else day

    left = 1
    while coupon(left) > settle:
        left += 1
    return coupon(left), coupon(left - 1), left


def _days(start: dt.datetime, end: dt.datetime, basis: int) -> int:
    return days_360(start, end, basis == 4) if basis in (0, 4) else (end - start).days


def _coupon_days(before: dt.datetime, after: dt.datetime, frequency: int, basis: int) -> float:
    return (after - before).days if basis == 1 else (365 if basis == 3 else 360) / frequency


@scalar("COUPDAYBS", *_COUPONS)
def coupdaybs(settle: dt.datetime, maturity: dt.datetime, frequency: int, basis: int) -> int:
    return _days(_coupons(settle, maturity, frequency)[0], settle, basis)


@scalar("COUPDAYS", *_COUPONS)
def coupdays(settle: dt.datetime, maturity: dt.datetime, frequency: int, basis: int) -> float:
    before, after, _ = _coupons(settle, maturity, frequency)
    return _coupon_days(before, after, frequency, basis)


@scalar("COUPDAYSNC", *_COUPONS)
def coupdaysnc(settle: dt.datetime, maturity: dt.datetime, frequency: int, basis: int) -> int:
    return _days(settle, _coupons(settle, maturity, frequency)[1], basis)


@scalar("COUPNUM", *_COUPONS)
def coupnum(settle: dt.datetime, maturity: dt.datetime, frequency: int, _basis: int) -> int:
    return _coupons(settle, maturity, frequency)[2]


_BOND = (day_of, day_of, real, real, _frequency, _BASIS)


def _price(
    settle: Any, maturity: Any, rate: float, annual: float, redemption: float, frequency: int, basis: int
) -> float:
    before, after, count = _coupons(settle, maturity, frequency)
    length = _coupon_days(before, after, frequency, basis)
    passed = _days(before, settle, basis)
    left = (length - passed if basis != 1 else (after - settle).days) / length
    coupon = 100 * rate / frequency
    accrued = coupon * passed / length
    if count == 1:
        return (redemption + coupon) / (1 + left * annual / frequency) - accrued
    base = 1 + annual / frequency
    worth = math.fsum(coupon / base ** (k + left) for k in range(count))
    return redemption / base ** (count - 1 + left) + worth - accrued


@scalar("PRICE", day_of, day_of, real, real, real, _frequency, _BASIS)
def price(*args: Any) -> float:
    _need(args[2] >= 0 and args[3] >= 0 and args[4] > 0)
    return _price(*args)


@scalar("YIELD", day_of, day_of, real, real, real, _frequency, _BASIS)
def yield_(
    settle: Any, maturity: Any, rate: float, paid: float, redemption: float, frequency: int, basis: int
) -> Shown:
    _need(rate >= 0 and paid > 0 and redemption > 0)
    return _share(_root(lambda y: _price(settle, maturity, rate, y, redemption, frequency, basis) - paid, rate or 0.05))


def _duration(settle: Any, maturity: Any, rate: float, annual: float, frequency: int, basis: int) -> float:
    before, after, count = _coupons(settle, maturity, frequency)
    length = _coupon_days(before, after, frequency, basis)
    left = (length - _days(before, settle, basis)) / length
    base, coupon = 1 + annual / frequency, 100 * rate / frequency
    flows = [(k + left, coupon + (100 if k == count - 1 else 0)) for k in range(count)]
    worth = math.fsum(flow / base**time for time, flow in flows)
    return math.fsum(time * flow / base**time for time, flow in flows) / worth / frequency


scalar("BONDDURATION", *_BOND)(_duration)


@scalar("BONDMDURATION", *_BOND)
def bondmduration(settle: Any, maturity: Any, rate: float, annual: float, frequency: int, basis: int) -> float:
    return _duration(settle, maturity, rate, annual, frequency, basis) / (1 + annual / frequency)


def _years(start: dt.datetime, end: dt.datetime, basis: int) -> float:
    _need(start < end)
    return float(year_share(start, end, basis))


@scalar("ACCRINT", day_of, day_of, day_of, real, real, _frequency, _BASIS)
def accrint(issue: Any, first: Any, settle: Any, rate: float, par: float, frequency: int, basis: int) -> float:
    _need(issue < settle and rate > 0 and par > 0)
    if basis != 1:
        return par * rate * _years(issue, settle, basis)
    months, periods = 12 // frequency, 0
    while move_months(issue, (periods + 1) * months) <= settle:
        periods += 1
    rest = (settle - move_months(issue, periods * months)).days
    return par * rate / frequency * (periods + rest / (move_months(issue, months) - issue).days)


@scalar("ACCRINTM", day_of, day_of, real, real, _BASIS)
def accrintm(issue: Any, settle: Any, rate: float, par: float, basis: int) -> float:
    _need(rate > 0 and par > 0)
    return par * rate * _years(issue, settle, basis)


@scalar("DISC", day_of, day_of, real, real, _BASIS)
def disc(settle: Any, maturity: Any, paid: float, redemption: float, basis: int) -> Shown:
    _need(paid > 0 and redemption > 0)
    return _share((redemption - paid) / redemption / _years(settle, maturity, basis))


@scalar("INTRATE YIELDDISC", day_of, day_of, real, real, _BASIS)
def intrate(settle: Any, maturity: Any, invested: float, returned: float, basis: int) -> Shown:
    _need(invested > 0 and returned > 0)
    return _share((returned - invested) / invested / _years(settle, maturity, basis))


@scalar("PRICEDISC", day_of, day_of, real, real, _BASIS)
def pricedisc(settle: Any, maturity: Any, rate: float, redemption: float, basis: int) -> float:
    _need(rate > 0 and redemption > 0)
    return redemption * (1 - rate * _years(settle, maturity, basis))


@scalar("RECEIVED", day_of, day_of, real, real, _BASIS)
def received(settle: Any, maturity: Any, invested: float, rate: float, basis: int) -> float:
    _need(invested > 0 and rate > 0)
    return invested / (1 - rate * _years(settle, maturity, basis))


@scalar("PRICEMAT", day_of, day_of, day_of, real, real, _BASIS)
def pricemat(settle: Any, maturity: Any, issue: Any, rate: float, annual: float, basis: int) -> float:
    held, whole_time, left = _maturity_times(settle, maturity, issue, basis)
    return (100 + whole_time * rate * 100) / (1 + left * annual) - held * rate * 100


@scalar("YIELDMAT", day_of, day_of, day_of, real, real, _BASIS)
def yieldmat(settle: Any, maturity: Any, issue: Any, rate: float, paid: float, basis: int) -> Shown:
    held, whole_time, left = _maturity_times(settle, maturity, issue, basis)
    cost = paid / 100 + held * rate
    return _share((1 + whole_time * rate - cost) / cost / left)


def _maturity_times(settle: Any, maturity: Any, issue: Any, basis: int) -> tuple[float, float, float]:
    return _years(issue, settle, basis), _years(issue, maturity, basis), _years(settle, maturity, basis)
