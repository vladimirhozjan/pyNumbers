"""Conditions ↔ the predicates that Numbers stores for highlighting rules and filters."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from ..core import decimal128
from ..core.schema import new
from ..formula.names import Uid
from ..formula.parser import cf_uuid, parse
from ..formula.render import NODE
from ..values import from_seconds, to_seconds
from ..when import UNITS, Condition

# Code of each condition by the type of its argument.
_NUMBER = {
    "equal": 5, "not_equal": 6, "greater_than": 7, "at_least": 8, "less_than": 9, "at_most": 10,
    "between": 13, "not_between": 32,
}  # fmt: skip
_DURATION = {
    "equal": 38, "not_equal": 39, "greater_than": 40, "at_least": 41, "less_than": 42, "at_most": 43,
    "between": 44, "not_between": 45,
}  # fmt: skip
_DATE = {"equal": 20, "before": 21, "less_than": 21, "after": 22, "greater_than": 22, "between": 23}
_TEXT = {
    "text_begins_with": 1, "text_ends_with": 2, "text_contains": 3, "text_lacks": 4,
    "text_not_begins_with": 61, "text_not_ends_with": 62,
    "equal": 36, "not_equal": 37,
}  # fmt: skip
_OTHER = {
    "today": 17, "yesterday": 18, "tomorrow": 19, "in_next": 24, "in_last": 25, "in_this": 33,
    "exactly": 26, "sooner_than": 27, "later_than": 28, "in_range": 29,
    "blank": 34, "not_blank": 35, "checked": 55, "not_checked": 56, "is_true": 59, "is_false": 60,
    "positive": 57, "negative": 58,
    "above_average": 11, "below_average": 12, "duplicate": 15, "unique": 16, "top": 30, "bottom": 31,
}  # fmt: skip
# These compare a cell with its whole column. The app itself writes their formulas.
FILTER_ONLY = frozenset({"top", "bottom", "above_average", "below_average", "duplicate", "unique"})
_AGO, _FROM_NOW = 6, 7
_PERCENT, _COUNT = 9, 10
_NAMES = {
    code: name
    for table in (_NUMBER, _DURATION, {k: v for k, v in _DATE.items() if "than" not in k}, _TEXT, _OTHER)
    for name, code in table.items()
} | {46: "above_average", 47: "below_average", 48: "top", 49: "bottom"}
# Formula text of each condition. ``C`` is the tested cell, ``A`` and ``B`` the arguments.
_FORMULAS = {
    "equal": "C=A",
    "not_equal": "C<>A",
    "greater_than": "C>A",
    "at_least": "C>=A",
    "less_than": "C<A",
    "at_most": "C<=A",
    "between": "AND(C>=A,C<=B)",
    "not_between": "OR(C<A,C>B)",
    "before": "C<A",
    "after": "C>=A+1",
    "text_begins_with": "LEFT(C,LEN(A))=A",
    "text_ends_with": "RIGHT(C,LEN(A))=A",
    "text_contains": "NOT(ISERROR(SEARCH(A,C)))",
    "text_lacks": "ISERROR(SEARCH(A,C))",
    "text_not_begins_with": "LEFT(C,LEN(A))<>A",
    "text_not_ends_with": "RIGHT(C,LEN(A))<>A",
    "is_true": "IFERROR(C=TRUE,FALSE)",
    "is_false": "IFERROR(C=FALSE,FALSE)",
    "checked": "IFERROR(C=TRUE,FALSE)",
    "not_checked": "IFERROR(C=FALSE,FALSE)",
    "positive": "AND(ISNUMBER(C),C>0)",
    "negative": "AND(ISNUMBER(C),C<0)",
    "today": "AND(C>=TODAY(),C<TODAY()+1)",
    "yesterday": "AND(C>=TODAY()-1,C<TODAY())",
    "tomorrow": "AND(C>=TODAY()+1,C<TODAY()+2)",
    "blank": "ISBLANK(C)",
    "not_blank": "NOT(ISBLANK(C))",
}
_THIS = {
    "days": "AND(C>=TODAY(),C<TODAY()+1)",
    "weeks": "AND(C>=TODAY()-WEEKDAY(TODAY())+1,C<TODAY()-WEEKDAY(TODAY())+8)",
    "months": "AND(C>=DATE(YEAR(TODAY()),MONTH(TODAY()),1),C<DATE(YEAR(TODAY()),MONTH(TODAY())+1,1))",
    "quarters": "AND(YEAR(C)=YEAR(TODAY()),ROUNDUP(MONTH(C)/3,0)=ROUNDUP(MONTH(TODAY())/3,0))",
    "years": "AND(C>=DATE(YEAR(TODAY()),1,1),C<DATE(YEAR(TODAY())+1,1,1))",
}
_REACH = {
    "days": "TODAY()+A",
    "weeks": "TODAY()+A*7",
    "months": "EDATE(TODAY(),A)",
    "quarters": "EDATE(TODAY(),A*3)",
    "years": "EDATE(TODAY(),A*12)",
}


def _code(condition: Condition) -> int:
    if condition.name in _OTHER:
        return _OTHER[condition.name]
    argument = condition.arguments[0]
    if hasattr(argument, "value") and hasattr(argument, "column"):
        argument = argument.value
    if isinstance(argument, dt.timedelta):
        table = _DURATION
    elif isinstance(argument, dt.date):
        table = _DATE
    elif isinstance(argument, str):
        table = _TEXT
    else:
        table = _TEXT if condition.name.startswith("text_") else _NUMBER
    if condition.name not in table:
        raise ValueError(f"{condition!r} does not work with a {type(argument).__name__}")
    return table[condition.name]


def _formula_text(condition: Condition) -> str:
    if condition.name == "in_this":
        return _THIS[condition.unit or "days"]
    if condition.name == "in_next":
        return f"AND(C>=TODAY(),C<{_REACH[condition.unit or 'days']}+1)"
    if condition.name == "in_last":
        begin = _REACH[condition.unit or "days"].replace("+A", "-A").replace(",A", ",-A")
        return f"AND(C>={begin},C<TODAY()+1)"
    if condition.name in _DISTANT:
        return _distant(condition)
    if condition.name in FILTER_ONLY:
        return "SUM(C)" if not condition.arguments else "SUM(C)+A"
    if condition.name == "equal" and isinstance(condition.arguments[0], dt.date):
        return "AND(C>=A,C<A+1)"
    return _FORMULAS[condition.name]


_DISTANT = frozenset({"exactly", "sooner_than", "later_than", "in_range"})


def _distant(condition: Condition) -> str:
    reach = _REACH[condition.unit or "days"]
    if condition.ago:
        reach = reach.replace("+A", "-A").replace(",A", ",-A")
    first, last = reach, reach.replace("A*", "B*").replace("-A", "-B").replace("+A", "+B").replace(",A)", ",B)")
    if condition.name == "sooner_than":
        return f"AND(NOT(ISBLANK(C)),C<{first})"
    if condition.name == "later_than":
        return f"C>={first}+1"
    if condition.name == "in_range":
        return f"AND(C>={last},C<{first}+1)" if condition.ago else f"AND(C>={first},C<{last}+1)"
    if condition.unit in ("days", "weeks"):
        return f"AND(C>={first},C<{first}+1)"
    # In months, quarters and years the app counts whole units.
    further = first.replace("-A", "-A-1").replace(",A", ",A+1") if "*" not in first else None
    if further is None:
        size = 3 if condition.unit == "quarters" else 12
        further = first.replace(f"-A*{size}", f"-A*{size}-{size}").replace(f",A*{size}", f",A*{size}+{size}")
    return f"AND(C>{further},C<{first}+1)" if condition.ago else f"AND(C>={first},C<{further})"


def to_record(
    condition: Condition, table: Uid, host: tuple[int, int], tested: tuple[int, int], *, highlighting: bool
) -> Any:
    """Build a ``RuleTest``.

    ``host`` is the (row, column) that the formula belongs to, ``tested`` the cell it looks at.
    """
    if highlighting and condition.name in FILTER_ONLY:
        raise ValueError(f"when.{condition.name} works in filters only")
    record = new(
        "RuleTest",
        kind=_code(condition),
        unit=_qualifier(condition),
        direction=(_AGO if condition.ago else _FROM_NOW) if condition.name in _DISTANT else 0,
        is_highlight=highlighting,
    )
    offset = tested[0] - host[0], tested[1] - host[1]
    record.tested_cell.CopyFrom(_cell_argument(offset, table))
    arguments = list(condition.arguments) + [None] * (2 - len(condition.arguments))
    for field, value in zip(("first_value", "second_value"), arguments, strict=True):
        getattr(record, field).CopyFrom(_argument(value, tested, table))
    record.formula.CopyFrom(_formula(condition, table, host, tested, linked=highlighting))
    return record


def _qualifier(condition: Condition) -> int:
    if condition.name in ("top", "bottom"):
        return _PERCENT if condition.percent else _COUNT
    return UNITS[condition.unit] if condition.unit else 0


def _cell_argument(offset: tuple[int, int], table: Uid) -> Any:
    return new(
        "RuleOperand",
        kind=4,
        cell={
            "row": offset[0],
            "column": offset[1],
            "table_uuid": {"low": table[0], "high": table[1]},
            "row_absolute": False,
            "column_absolute": False,
            "whole_column": False,
            "field_7": 0,
        },
        row_absolute=False,
        column_absolute=False,
    )


def _argument(value: Any, tested: tuple[int, int], table: Uid) -> Any:
    if value is None:
        return new("RuleOperand", kind=0)
    if hasattr(value, "column"):
        return _cell_argument((value.row - tested[0], value.column - tested[1]), table)
    if isinstance(value, bool):
        raise TypeError("a condition cannot compare with True or False; compare with 1 or 0")
    if isinstance(value, (int, float)):
        low, high = decimal128.split(value)
        data = {"number": float(value), "decimal_low": low, "decimal_high": high}
        return new("RuleOperand", kind=1, constant=data)
    if isinstance(value, str):
        return new("RuleOperand", kind=3, constant={"text": value})
    if isinstance(value, dt.timedelta):
        data = {"duration": value.total_seconds(), "field_7": 16}
        return new("RuleOperand", kind=5, constant=data)
    if isinstance(value, dt.date):
        return new("RuleOperand", kind=2, constant={"date": to_seconds(value)})
    raise TypeError(f"a condition cannot compare with {type(value).__name__}")


def _literal(value: Any) -> str:
    if isinstance(value, str):
        return '"' + value.replace('"', '""') + '"'
    if isinstance(value, dt.timedelta):
        return f"DURATION(0,0,0,0,{value.total_seconds()!r})"
    if isinstance(value, dt.datetime) and value.time() != dt.time():
        return f'(DATE({value.year},{value.month},{value.day})+TIMEVALUE("{value:%H:%M:%S}"))'
    if isinstance(value, dt.date):
        return f"DATE({value.year},{value.month},{value.day})"
    if hasattr(value, "column"):
        return value.name
    return repr(value)


def _formula(condition: Condition, table: Uid, host: tuple[int, int], tested: tuple[int, int], *, linked: bool) -> Any:
    # The tested cell gets a name that no argument has; its nodes are then given their final form.
    names = {"C": "$ZZZ$999999"}
    for letter, value in zip("AB", condition.arguments, strict=False):
        names[letter] = _literal(value)
    text = _fill(_formula_text(condition), names)
    formula = parse(text, *host)
    home = new("UuidWords", **cf_uuid(table))
    for node in formula.tokens.tokens:
        if node.kind != NODE["CELL"]:
            continue
        node.table.uuid.CopyFrom(home)
        if node.column.absolute:
            if linked:
                node.ClearField("column")
                node.ClearField("row")
                node.kind = NODE["TESTED_CELL"]
            else:
                node.column.column, node.column.absolute = tested[1] - host[1], False
                node.row.row, node.row.absolute = tested[0] - host[0], False
    return formula


def _fill(text: str, names: dict[str, str]) -> str:
    """Put values in place of the single letters C, A and B."""
    return re.sub(r"\b[CAB]\b", lambda m: names[m[0]], text)


def from_record(record: Any, cell_at: Any) -> Condition:
    """Decode a predicate. ``cell_at(row offset, column offset)`` gives a cell for a reference."""
    code = record.kind
    name = _NAMES.get(code, f"unknown_{code}")
    arguments = []
    for part in (record.first_value, record.second_value):
        data = part.constant
        if part.kind == 4:
            ref = part.cell
            arguments.append(cell_at(ref.row, ref.column))
        elif data.HasField("text"):
            arguments.append(data.text)
        elif data.HasField("date"):
            arguments.append(from_seconds(data.date))
        elif data.HasField("duration"):
            arguments.append(dt.timedelta(seconds=data.duration))
        elif data.HasField("number"):
            number = data.number
            arguments.append(int(number) if number == int(number) else number)
    units = {number: unit for unit, number in UNITS.items()}
    unit = None if name in ("top", "bottom") else units.get(record.unit)
    ago = name in _DISTANT and record.direction == _AGO
    percent = name in ("top", "bottom") and record.unit == _PERCENT
    return Condition(name, tuple(arguments), unit, ago, percent)  # type: ignore[arg-type]
