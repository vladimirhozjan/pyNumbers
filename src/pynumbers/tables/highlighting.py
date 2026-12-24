"""Conditional highlighting: styles that follow the value of a cell."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..core.schema import new
from ..styles import CELL_STYLE, TEXT_STYLE, Style, handled
from ..when import Condition
from . import predicates

if TYPE_CHECKING:
    from .data import TableData
    from .table import Table


@dataclass(frozen=True, slots=True, init=False)
class Rule:
    """Style for cells that meet a condition: ``Rule(when.less_than(0), color="red", bold=True)``."""

    condition: Condition
    style: Style

    def __init__(self, condition: Condition, style: Style | None = None, **parts: Any) -> None:
        look = Style.of(parts)
        object.__setattr__(self, "condition", condition)
        object.__setattr__(self, "style", look if style is None else style | look)


def write_rules(data: TableData, rules: Sequence[Rule], first: tuple[int, int]) -> int:
    """Store a set of rules and return its object. References count from the ``first`` cell."""
    styles = data.context.styles
    home = data.list("highlighting").identifier
    if not all(isinstance(rule, Rule) for rule in rules):
        raise TypeError("highlight cells with rules: Rule(when.greater_than(100), fill='salmon')")
    record = new("HighlightRules", rule_count=len(rules), rules={})
    bases = {"cell_style": (data.region_style("body", "cell_style"), CELL_STYLE),
             "paragraph_style": (data.region_style("body", "text_style"), TEXT_STYLE)}  # fmt: skip
    for rule in rules:
        made = record.rules.rules.add()
        predicate = predicates.to_record(rule.condition, data.uid, first, first, highlighting=True)
        made.test.CopyFrom(predicate)
        for field, (base, kind) in bases.items():
            parts = {n: v for n, v in rule.style.items() if n in handled(kind)}
            getattr(made, field).id = styles.detached(base, parts, home)
    return data.store.add(record, near=home).id


def read_rules(table: Table, identifier: int, row: int, column: int) -> list[Rule]:
    data = table._data
    styles = data.context.styles
    found = []
    for rule in data.store[identifier].rules.rules:
        condition = predicates.from_record(rule.test, lambda r, c: table[row + r, column + c])
        parts: dict[str, Any] = {}
        for reference in (rule.cell_style, rule.paragraph_style):
            if reference.id in data.store:
                parts |= styles.own_values(reference.id)
        found.append(Rule(condition, **parts))
    return found
