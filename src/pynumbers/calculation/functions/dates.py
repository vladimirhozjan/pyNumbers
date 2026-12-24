"""Dates, times and durations."""

from __future__ import annotations

import calendar
import datetime as dt
from decimal import Decimal
from typing import Any

from ...core.locales import current
from ...display import UNIT_NAMES, natural_units, week_of_year
from ...formats import Date
from .. import values as v
from ..scope import array_of
from ..values import DAY, OMITTED, CalcError, Shown
from .registry import Optional, anything, date, duration, function, number, one, scalar, truth, whole

_CLOCK = Date("h:mm\u202fa")


def day_of(value: Any) -> dt.datetime:
    return date(value).replace(hour=0, minute=0, second=0, microsecond=0)


def _days(start: dt.datetime, end: dt.datetime) -> int:
    return (v.on_time_line(end) - v.on_time_line(start)).days


def make(year: int, month: int, day: int) -> dt.datetime:
    """Build a date; months and days may run over."""
    year, month = year + (month - 1) // 12, (month - 1) % 12 + 1
    try:
        return dt.datetime(year, month, 1) + (day - 1) * DAY
    except (ValueError, OverflowError):
        raise CalcError("Python has no such date") from None


def move_months(day: dt.datetime, months: int) -> dt.datetime:
    first = make(day.year, day.month + months, 1)
    return first.replace(day=min(day.day, month_length(first)))


def month_length(day: dt.date) -> int:
    return calendar.monthrange(day.year, day.month)[1]


def days_long(days: int) -> Shown:
    """A duration that is shown in days."""
    return v.with_units(days * DAY, 1, 1)


scalar("DATE", whole, whole, whole)(make)
scalar("YEAR", date)(lambda d: d.year)
scalar("MONTH", date)(lambda d: d.month)
scalar("DAY", date)(lambda d: d.day)
scalar("HOUR", date)(lambda d: d.hour)
scalar("MINUTE", date)(lambda d: d.minute)
scalar("SECOND", date)(lambda d: d.second)
scalar("DATEVALUE", date)(day_of)
_MOMENT = Date("M/d/yy h:mm\u202fa")
function("NOW", 0, 0, scope=True)(lambda scope: Shown(scope.book.now(), _MOMENT))
function("TODAY", 0, 0, scope=True)(lambda scope: day_of(scope.book.now()))


@scalar("TIME", number, number, number)
def time(hours: Any, minutes: Any, seconds: Any) -> Shown:
    if min(hours, minutes, seconds) < 0:
        raise CalcError("a time cannot be negative")
    length = int((v.exact(hours) * 3600 + v.exact(minutes) * 60 + v.exact(seconds)) % 86400)
    return Shown(dt.datetime(1904, 1, 1) + dt.timedelta(seconds=length), _CLOCK)


@scalar("TIMEVALUE", date)
def timevalue(moment: dt.datetime) -> Any:
    return v.seconds_of(moment - day_of(moment)) / 86400


def _named(names: tuple[str, ...], index: int) -> str:
    if not 1 <= index <= len(names):
        raise CalcError("there is no such day or month")
    return names[index - 1]


@scalar("DAYNAME", anything)
def dayname(value: Any) -> str:
    if v.kind_of(value) == "date":
        return current().days[0][v.on_time_line(value).isoweekday() % 7]
    return _named(current().days[0], whole(value))


scalar("MONTHNAME", whole)(lambda month: _named(current().months[1], month))


scalar("DAYS", day_of, day_of)(lambda end, start: _days(start, end))


def days_360(start: dt.date, end: dt.date, european: bool = False) -> int:
    """Days between two dates with months of 30 days."""
    first, last = start.day, end.day
    if european:
        first, last = min(first, 30), min(last, 30)
    else:
        if last == 31 and first >= 30:
            last = 30
        if first == 31 or (start.month == 2 and first == month_length(start)):
            first = 30
    return (end.year - start.year) * 360 + (end.month - start.month) * 30 + last - first


scalar("DAYS360", day_of, day_of, Optional(truth, False))(lambda a, b, european: days_long(days_360(a, b, european)))


@scalar("DATEDIF", day_of, day_of, v.to_text)
def datedif(start: dt.datetime, end: dt.datetime, unit: str) -> int:
    if start > end:
        raise CalcError("the first date must not be later")
    months = (end.year - start.year) * 12 + end.month - start.month
    if end < move_months(start, months):
        months -= 1
    unit = unit.upper()
    if unit == "D":
        return _days(start, end)
    if unit == "M":
        return months
    if unit == "Y":
        return months // 12
    if unit == "YM":
        return months % 12
    if unit == "MD":
        if end.day >= start.day:
            return end.day - start.day
        before = make(end.year, end.month - 1, 1)
        return month_length(before) - start.day + end.day
    if unit == "YD":
        return (end - move_months(start, months // 12 * 12)).days
    raise CalcError("DATEDIF has no such unit")


scalar("EDATE", date, whole)(move_months)


@scalar("EOMONTH", day_of, whole)
def eomonth(day: dt.datetime, months: int) -> dt.datetime:
    return make(day.year, day.month + months + 1, 0)


scalar("ISOWEEKNUM", date)(lambda d: d.isocalendar()[1])


@scalar("WEEKNUM", date, Optional(whole, 1))
def weeknum(day: dt.datetime, first: int) -> int:
    if first not in (1, 2):
        raise CalcError("the first day is 1 (Sunday) or 2 (Monday)")
    return week_of_year(day.date(), 6 if first == 1 else 0)


@scalar("WEEKDAY", date, Optional(whole, 1))
def weekday(day: dt.datetime, first: int) -> int:
    if first not in (1, 2, 3):
        raise CalcError("the first day is 1, 2 or 3")
    day = v.on_time_line(day)
    return {1: day.isoweekday() % 7 + 1, 2: day.isoweekday(), 3: day.weekday()}[first]


def _free_days(cells: Any) -> set[dt.date]:
    if cells is OMITTED:
        return set()
    return {v.bare(x).date() for x in array_of(cells) if v.kind_of(v.bare(x)) == "date"}


@function("WORKDAY", 2, 3)
def workday(start: Any, count: Any, free: Any = OMITTED) -> dt.datetime:
    day, left, off = one(start, day_of), one(count, whole), _free_days(free)
    step = DAY if left > 0 else -DAY
    left = abs(left)
    while left:
        day += step
        left -= day.weekday() < 5 and day.date() not in off
    return day


@function("NETWORKDAYS", 2, 3)
def networkdays(start: Any, end: Any, free: Any = OMITTED) -> Shown:
    first, last, off = one(start, day_of), one(end, day_of), _free_days(free)
    sign = 1 if first <= last else -1
    first, last = min(first, last), max(first, last)
    span = (last - first).days + 1
    weeks, rest = divmod(span, 7)
    count = weeks * 5 + sum((first + i * DAY).weekday() < 5 for i in range(rest))
    count -= sum(first.date() <= day <= last.date() and day.weekday() < 5 for day in off)
    return days_long(sign * count)


def _is_february_end(day: dt.date) -> bool:
    return day.month == 2 and day.day == month_length(day)


def year_share(start: dt.date, end: dt.date, basis: int) -> Any:
    """Part of a year between two dates; ``basis`` says how days are counted."""
    if start > end:
        start, end = end, start
    days = (end - start).days
    if basis == 0:
        if _is_february_end(start) and _is_february_end(end):
            return Decimal((end.year - start.year) * 360) / 360
        return Decimal(days_360(start, end)) / 360
    if basis == 1:
        return Decimal(days) / _year_length(start, end)
    if basis in (2, 3):
        return Decimal(days) / (360 if basis == 2 else 365)
    if basis == 4:
        return Decimal(days_360(start, end, european=True)) / 360
    raise CalcError("the basis of days is a number from 0 to 4")


def _year_length(start: dt.date, end: dt.date) -> Any:
    if (end.year, end.month, end.day) > (start.year + 1, start.month, start.day):
        years = range(start.year, end.year + 1)
        return Decimal(sum(366 if calendar.isleap(year) else 365 for year in years)) / len(years)
    if start.year == end.year:
        return 366 if calendar.isleap(start.year) else 365
    leap_days = [dt.datetime(y, 2, 29) for y in (start.year, end.year) if calendar.isleap(y)]
    return 366 if any(start <= day <= end for day in leap_days) else 365


scalar("YEARFRAC", day_of, day_of, Optional(whole, 0))(year_share)


# -- durations -----------------------------------------------------------------------------------


@scalar("DURATION", number, *[Optional(number, 0)] * 5)
def duration_(*parts: Any) -> Shown:
    lengths = (604800, 86400, 3600, 60, 1, Decimal("0.001"))
    seconds = sum(v.exact(part) * length for part, length in zip(parts, lengths, strict=True))
    value = v.duration_of(seconds)
    used = [i for i, part in enumerate(parts) if part] or [0]
    return v.with_units(value, used[0], max(used[-1], natural_units(v.seconds_of(value))[1]))


def _in(name: str, unit: str) -> None:
    scalar(name, duration)(lambda span: v.in_unit(span, unit))


for _unit in UNIT_NAMES:
    _in(f"DUR2{_unit.upper()}", _unit)
