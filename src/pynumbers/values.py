"""Cell values that Python has no exact type for, and time conversions."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

EPOCH = dt.datetime(2001, 1, 1)
_REFORM = dt.datetime(1582, 10, 15)
_SECOND_DAY = dt.datetime(1, 1, 3)


def _julian_lag(moment: dt.datetime) -> dt.timedelta:
    """How many days the Julian calendar was behind at a date of that calendar."""
    year = moment.year - (moment.month < 3)
    return dt.timedelta(days=year // 100 - year // 400 - 2)


def on_time_line(moment: dt.datetime) -> dt.datetime:
    """Move a date before the calendar reform of 1582 to where Python counts its days.

    Like history books, the app writes those dates in the Julian calendar.
    """
    return moment if moment >= _REFORM else max(moment, _SECOND_DAY) + _julian_lag(moment)


def on_calendar(moment: dt.datetime) -> dt.datetime:
    """The reverse of :func:`on_time_line`. February 29 of 1500 and the like, which Python lacks, becomes March 1."""
    if moment >= _REFORM:
        return moment
    written = moment - _julian_lag(moment)
    return written if on_time_line(written) == moment else moment - _julian_lag(written - dt.timedelta(days=1))


def to_seconds(moment: dt.date) -> float:
    """Convert a date to seconds since 2001. Numbers stores local wall-clock time without a zone."""
    if not isinstance(moment, dt.datetime):
        moment = dt.datetime(moment.year, moment.month, moment.day)
    if moment.tzinfo is not None:
        raise ValueError("Numbers has no time zones: give a datetime without tzinfo")
    lag = _julian_lag(moment) if moment < _REFORM else dt.timedelta()
    return (moment - EPOCH + lag).total_seconds()


def from_seconds(seconds: float) -> dt.datetime:
    passed = dt.timedelta(seconds=seconds)
    if passed < dt.datetime.min - EPOCH:  # The first two days of the Julian calendar are before Python's first day.
        return EPOCH + (passed + dt.timedelta(days=2))
    return on_calendar(EPOCH + passed)


@dataclass(frozen=True, slots=True)
class CellError:
    """The value of a cell whose formula fails, shown in the app as a red triangle."""

    message: str = ""

    def __str__(self) -> str:
        return self.message or "error"
