"""The kinds of charts and their numbers in the file."""

from __future__ import annotations

from typing import Literal, get_args

ChartKind = Literal[
    "column", "bar", "line", "area", "pie", "donut", "stacked_column", "stacked_bar", "stacked_area",
    "scatter", "bubble", "mixed", "two_axis", "radar",
    "column_3d", "bar_3d", "line_3d", "area_3d", "pie_3d", "donut_3d",
    "stacked_column_3d", "stacked_bar_3d", "stacked_area_3d",
    "interactive_column", "interactive_bar", "interactive_scatter", "interactive_bubble",
]  # fmt: skip
KINDS: dict[str, int] = {
    "column": 1, "bar": 2, "line": 3, "area": 4, "pie": 5, "stacked_column": 6, "stacked_bar": 7,
    "stacked_area": 8, "scatter": 9, "mixed": 10, "two_axis": 11, "column_3d": 12, "bar_3d": 13,
    "line_3d": 14, "area_3d": 15, "pie_3d": 16, "stacked_column_3d": 17, "stacked_bar_3d": 18,
    "stacked_area_3d": 19, "interactive_column": 20, "interactive_bar": 21, "bubble": 22,
    "interactive_scatter": 23, "interactive_bubble": 24, "donut": 25, "donut_3d": 26, "radar": 27,
}  # fmt: skip
KIND_NAMES = {number: name for name, number in KINDS.items()}
ROUND = frozenset({"pie", "donut", "pie_3d", "donut_3d"})
TWO_AXES = frozenset({"mixed", "two_axis"})
SeriesType = Literal["line", "area", "column"]
SERIES_TYPES: tuple[SeriesType, ...] = get_args(SeriesType)
SeriesIn = Literal["columns", "rows"]


def base_kind(kind: str) -> str:
    return kind.removesuffix("_3d").removeprefix("interactive_")


def number_of(kind: str) -> int:
    if kind not in KINDS:
        raise ValueError(f"no chart {kind!r}; use one of {', '.join(KINDS)}")
    return KINDS[kind]
