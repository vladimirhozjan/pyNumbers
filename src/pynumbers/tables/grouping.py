"""Rows in groups by value, as categories and pivot tables store them."""

from __future__ import annotations

import datetime as dt
import statistics
from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from math import prod
from typing import TYPE_CHECKING, Any, Literal, get_args

from ..core import decimal128
from ..core.schema import new
from ..core.store import ObjectStore, new_uuid
from ..display import natural_units
from ..engine import WATCHER_KIND, owner_uid
from ..formats import Duration
from ..formula.names import Uid
from ..formula.references import Precedent
from ..formula.render import NODE
from ..values import to_seconds

if TYPE_CHECKING:
    from .data import TableData

GroupedBy = Literal["value", "year", "month", "weekday", "day", "week", "quarter", "month_of_year", "quarter_of_year"]
GROUPINGS: tuple[GroupedBy, ...] = get_args(GroupedBy)
_DATE_PATTERNS = ("d. M. y", "yyyy", "LLLL yyyy", "EEEE", "d/M/yyyy", "yyyy'-W'w", "yyyy-QQQ", "LLLL", "QQQ")
Summary = Literal[
    "sum",
    "average",
    "minimum",
    "maximum",
    "count",
    "count_numbers",
    "count_unique",
    "count_rows",
    "count_duplicates",
    "count_blank",
    "median",
    "mode",
    "product",
    "range",
    "stdev",
    "stdevp",
    "variance",
    "variancep",
]
SUMMARIES: dict[Summary, int] = {
    "sum": 2,
    "minimum": 4,
    "maximum": 5,
    "count": 1,
    "count_numbers": 13,
    "count_unique": 14,
    "count_rows": 15,
    "count_duplicates": 16,
    "count_blank": 17,
    "average": 18,
    "median": 19,
    "mode": 20,
    "product": 21,
    "range": 22,
    "stdev": 26,
    "stdevp": 28,
    "variance": 30,
    "variancep": 32,
}
# The app also has an average that takes text as zero.
GROUP_NAME = 9  # The group row shows the value that its rows share.
SUMMARY_NAMES = {3: "average"} | {code: name for name, code in SUMMARIES.items()}


# Fixed lines that the app adds to its view of a table in categories.
CATEGORY_COLUMN = {"low": 8751179515808735587, "high": 31082598536012576}
ALL_ROWS = {"low": 1, "high": 1 << 56}
ROOT = {"low": 1, "high": 0}

PLAIN_NUMBER = {
    "kind": 256,
    "decimals": 253,
    "negative_style": 0,
    "thousands_separator": False,
}
# Cells 0 to 7 of the graph watch the table itself; groups follow.
_FIXED_CELLS = 8
_WATCHERS = (
    "field_7",
    "field_8",
    "field_10",
    "field_9",
    "field_11",
    "field_12",
    "field_13",
    "field_16",
)


Path = tuple[str, ...]


@dataclass(slots=True)
class Group:
    """Rows with the same value. ``groups`` holds the next level.

    ``summaries`` maps column letters to the summary that the group row shows.
    """

    value: Any
    rows: list[int]
    by: GroupedBy = "value"
    level: int = 0
    groups: list[Group] = field(default_factory=list)
    collapsed: bool = False
    summaries: dict[str, Any] = field(default_factory=dict)
    uid: Any = None
    name: str = ""
    cells: list[int] = field(default_factory=list)

    def walk(self) -> Iterator[Group]:
        yield self
        for group in self.groups:
            yield from group.walk()


SUMMARY_TITLES = {
    2: "Sum", 3: "Average", 18: "Average", 4: "Minimum", 5: "Maximum", 1: "Count", 9: "Group Name",
}  # fmt: skip


def key(uid: Any) -> tuple[int, int]:
    return uid.low, uid.high


def make_uuid(parts: dict[str, int]) -> Any:
    return new("Uuid", **parts)


def column_positions(data: TableData) -> dict[tuple[int, int], int]:
    return {key(uid): index for index, uid in enumerate(data.line_uids(1))}


def summary_name(code: int) -> str:
    return SUMMARY_NAMES.get(code, f"summary {code}")


def date_pattern(by: GroupedBy) -> str:
    """Return the format in which the app writes the date of a group."""
    return _DATE_PATTERNS[GROUPINGS.index(by)]


def group_value(value: Any, by: GroupedBy) -> Any:
    """Return the value that stands for a group, the same as the app would choose."""
    if by == "value" or not isinstance(value, dt.date):
        return value
    day = dt.datetime(value.year, value.month, value.day)
    quarter = (day.month - 1) // 3 * 3 + 1
    sunday_first = (day.weekday() + 1) % 7
    match by:
        case "year":
            return day.replace(month=1, day=1)
        case "month":
            return day.replace(day=1)
        case "weekday":
            return dt.datetime(2018, 1, 7 + sunday_first)
        case "week":
            return day + dt.timedelta(days=6 - sunday_first)
        case "quarter":
            return day.replace(month=quarter, day=1)
        case "month_of_year":
            return dt.datetime(2020, day.month, 1)
        case "quarter_of_year":
            return dt.datetime(2020, quarter, 1)
    return day


def _mode(numbers: list[Any]) -> Any:
    ((number, times),) = Counter(numbers).most_common(1)
    return number if times > 1 else None


_CALCULATE: dict[str, Callable[[list[Any]], Any]] = {
    "sum": sum,
    "average": lambda numbers: sum(numbers) / len(numbers),
    "minimum": min,
    "maximum": max,
    "median": statistics.median,
    "mode": _mode,
    "product": prod,
    "range": lambda numbers: max(numbers) - min(numbers),
    "stdev": lambda numbers: statistics.stdev(numbers) if len(numbers) > 1 else None,
    "stdevp": statistics.pstdev,
    "variance": lambda numbers: statistics.variance(numbers) if len(numbers) > 1 else None,
    "variancep": statistics.pvariance,
}


def summarize(values: list[Any], summary: str) -> Any:
    """Return the summary of a group, or None if only the app can calculate it."""
    present = [value for value in values if value is not None]
    numbers = [value for value in present if isinstance(value, (int, float)) and not isinstance(value, bool)]
    match summary:
        case "count":
            return len(present)
        case "count_rows":
            return len(values)
        case "count_numbers":
            return len(numbers)
        case "count_blank":
            return len(values) - len(present)
        case "count_unique":
            return len({value.lower() if isinstance(value, str) else value for value in present})
    calculate = _CALCULATE.get(summary)
    return calculate(numbers) if calculate and numbers and len(numbers) == len(present) else None


_PLAIN = bool, int, float, dt.date, dt.timedelta


Read = Callable[[int, int], Any]
"""Gives the value of a cell by its row and column."""


def split(read: Read, group: Group, levels: list[tuple[int, GroupedBy]]) -> None:
    """Divide the rows of a group by the value in the first column, then each part by the next."""
    if not levels:
        return
    (column, by), *deeper = levels
    found: dict[Hashable, Group] = {}
    for row in group.rows:
        value = group_value(read(row, column), by)
        value = str(value) if value is not None and not isinstance(value, _PLAIN) else value
        # Like the app, take texts that differ only in case as one group.
        same = type(value) is bool, value.lower() if isinstance(value, str) else value
        found.setdefault(same, Group(value, [], by, group.level + 1)).rows.append(row)
    group.groups = list(found.values())
    for item in group.groups:
        split(read, item, deeper)


def write_uids(record: Any, axis: int, uids: Iterable[Any]) -> None:
    """Write the UUIDs of rows (axis 0) or columns (axis 1) to a UUID map."""
    name = ("row", "column")[axis]
    copies = [new("Uuid", low=u.low, high=u.high) for u in uids]
    order = sorted(range(len(copies)), key=lambda i: (copies[i].high, copies[i].low))
    ranks = [0] * len(copies)
    for rank, index in enumerate(order):
        ranks[index] = rank
    for suffix, values in (("positions", order), ("order", ranks)):
        target = getattr(record, f"{name}_{suffix}")
        del target[:]
        target.extend(values)
    target = getattr(record, f"{name}_uuids")
    del target[:]
    target.extend(copies[i] for i in order)


def name_groups(group: Group, known: dict[Path, Any], path: Path = ()) -> None:
    """Give each group a name and an identifier. A group with the same values keeps its identifier."""
    for item in group.groups:
        item.name = _name_of(_cell_value(item))
        here = (*path, item.name)
        if here not in known:
            fresh = new_uuid()
            fresh.high &= ~(1 << 56)  # This bit marks the row with the label of a group.
            known[here] = fresh
        item.uid = known[here]
        name_groups(item, known, here)


def stored_groups(store: ObjectStore) -> dict[Path, Any]:
    """Return the identifiers of all groups in the document, by the values on the way to them."""
    found: dict[Path, Any] = {}

    def walk(node: Any, path: Path) -> None:
        for child in [*node.children, *(store[link] for link in node.child_records if link.id in store)]:
            here = (*path, _name_of(child.value))
            found.setdefault(here, new("Uuid", low=child.uuid.low, high=child.uuid.high))
            walk(child, here)

    for identifier in store.find("Grouping"):
        walk(store[identifier].group, ())
    return found


def _name_of(value: Any) -> str:
    """Return a text that is the same for equal values. Capital letters make no difference."""
    match value.kind:
        case 2:
            return f"yes_no {value.yes_no.value}"
        case 3:
            return f"date {value.date.seconds:.0f}"
        case 4:
            return f"number {value.number.value!r}"
        case 5:
            return f"text {value.text.value.lower()}"
    return "empty"


def _index_set(rows: Iterable[int]) -> Any:
    record = new("IndexSet")
    for row in rows:
        last = record.ranges[-1] if record.ranges else None
        end = None if last is None else last.last if last.HasField("last") else last.first
        if last is not None and end == row - 1:
            last.last = row
        else:
            record.ranges.add(first=row)
    return record


def _cell_value(group: Group) -> Any:
    value = group.value
    record = new("CellValue", kind=1)
    if isinstance(value, bool):
        record.kind = 2
        record.yes_no.value = value
    elif isinstance(value, dt.date):
        record.kind = 3
        record.date.seconds = to_seconds(value)
        record.date.format.kind = 261
        record.date.format.date_pattern = date_pattern(group.by)
    elif isinstance(value, (int, float, dt.timedelta)):
        record.kind = 4
        number = record.number
        form, unit = new("NumberFormat", **PLAIN_NUMBER), 0
        if isinstance(value, dt.timedelta):
            value, form = value.total_seconds(), Duration().to_record()
            unit = 1 + natural_units(Decimal(str(value)))[0]
        number.value, number.unit, number.format_chosen = float(value), unit, False
        number.decimal_low, number.decimal_high = decimal128.split(value)
        number.format.CopyFrom(form)
    elif value is not None:
        record.kind = 5
        record.text.value = value
        record.text.format.kind = 260
        record.text.format_chosen = False
    return record


def _node(group: Group, parent: Group | None) -> Any:
    uid = ROOT if parent is None else group.uid
    node = new("CategoryGroup", uuid=uid, label={})
    for cell in group.cells:
        node.cells.add(column=cell, row=0)
    rows = _index_set(group.rows)
    node.row_indexes.CopyFrom(rows)
    node.rows.CopyFrom(rows)
    if parent is not None:
        node.value.CopyFrom(_cell_value(group))
        manager = node.label
        manager.value.CopyFrom(node.value)
        shown = node.value.ListFields()[-1][1]
        manager.format.CopyFrom(shown.format if hasattr(shown, "format") else new("NumberFormat", kind=260))
        manager.rows.CopyFrom(rows)
    node.children.extend(_node(item, group) for item in group.groups)
    return node


def _aggregate(group: Group, number: int) -> Any:
    node = new("GroupTotalsNode", cell={"column": group.cells[number], "row": 0})
    node.children.extend(_aggregate(item, number) for item in group.groups)
    return node


def summary_formula(grouping: Any, summary: Any, group: Any, level: int) -> Any:
    """Return the formula that stands for the summary of one group."""
    flags = {
        "first_row": False,
        "first_column": True,
        "last_row": False,
        "last_column": False,
    }
    reference = {
        "grouping_uuid": grouping,
        "column_uuid": summary.column_uuid,
        "summary": summary.function,
        "level": 2 * level,
        "absolute": flags,
        "group_uuid": group,
        "field_13": 65535,
    }
    formula = new("Formula")
    formula.tokens.tokens.add(kind=NODE["GROUP_VALUE"], group_value={"address": reference})
    return formula


def store_groups(data: TableData, record: Any, root: Group, kind: int, *, is_pivot: bool = False) -> None:
    """Store a tree of groups in a ``Grouping`` as the app would have calculated it, with its graph.

    ``kind`` tells the formula owners of a table apart. Every group gets a cell per summed
    column in the graph (``Group.cells``); formulas elsewhere point to those.
    """
    store = data.store
    summed = summed_columns(record)
    every = [*(group for group in root.walk() if group is not root), root]
    for index, group in enumerate(every):
        group.cells = [_FIXED_CELLS + number * len(every) + index for number in range(len(summed))]
    record.group.CopyFrom(_node(root, None))
    old = [reference.id for reference in (record.group_record, *record.totals_records)]
    record.ClearField("group_record")
    del record.totals_records[:], record.totals[:]
    store.drop(*(identifier for identifier in old if identifier in store))
    for number, uid in enumerate(summed):
        record.totals.add(uuid=uid, node=_aggregate(root, number))
    record.row_uuids.Clear()
    record.row_uuids.uuids.extend(data.line_uids(0))

    table = data.uid
    own = owner_uid(table, kind)
    positions = column_positions(data)
    grouped = [positions[key(g.column_uuid)] for g in record.columns]
    # Rows alone have no column to sum: there the first column stands for them.
    columns = [positions.get(key(uid), 0) for uid in summed]
    for column, name in enumerate(_WATCHERS):
        coordinate = getattr(record, name)
        coordinate.column, coordinate.row = column, 0
    reads: dict[int, list[Precedent]] = {column: [] for column in range(_FIXED_CELLS)}
    reads[0] = [graph_cell(own, 2)]
    reads[1] = [Precedent(table, None, column, None, column) for column in grouped]
    reads[2] = [Precedent(table, 0, column, 0, column) for column in grouped]
    reads[3] = [graph_cell(own, column) for column in root.cells]
    always = []
    if is_pivot:
        # These groups do not follow edits of the table, only what its filters hide.
        reads[1] = reads[2] = []
        reads[7] = [graph_cell(owner_uid(table, WATCHER_KIND), 11)]
        always = [graph_cell(own, 7)]
    for group in every:
        for number, column in enumerate(columns):
            below = [graph_cell(own, item.cells[number]) for item in group.groups]
            cells = below or [Precedent(table, row, column, row, column) for row in group.rows]
            reads[group.cells[number]] = always + cells
    data.context.engine.write(table, ((0, column, item) for column, item in sorted(reads.items())), kind=kind)


def graph_cell(owner: Uid, column: int) -> Precedent:
    return Precedent(owner, 0, column, 0, column)


def summed_columns(record: Any) -> list[Any]:
    """Return the identifiers of the columns with a summary. Each has its own cells in the graph."""
    return list({key(a.column_uuid): a.column_uuid for a in record.summaries}.values())
