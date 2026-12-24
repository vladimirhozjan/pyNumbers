"""Summaries of groups in categories. They treat texts, blanks and errors in their own way."""

from __future__ import annotations

from typing import Any

from .compiler import apply
from .values import RANK, Array, CalcError, bare, divide, kind_of, same_key

NO_SUMMARY = "–"
"""What a group shows if its values do not have the summary."""


def _same(value: Any) -> Any:
    return "error" if isinstance(value, CalcError) else same_key(bare(value))


class _Sample:
    """The values of a group. If kinds are mixed, numbers count before dates, durations, truth values and texts."""

    def __init__(self, values: list[Any]) -> None:
        self.values = values
        self.present = [value for value in values if value is not None]
        self.sound = [value for value in self.present if not isinstance(value, CalcError)]
        kinds: dict[str, list[Any]] = {}
        for value in self.sound:
            kinds.setdefault(kind_of(bare(value)), []).append(value)
        numbers, self.dates, self.durations, self.truths, self.texts = (
            kinds.get(kind, []) for kind in ("number", "date", "duration", "truth", "text")
        )
        self.measured = numbers or self.dates or self.durations
        self.chosen = self.measured or self.truths or self.texts
        self.is_mixed = sum(map(bool, (numbers, self.dates, self.durations))) > 1

    def call(self, function: str) -> Any:
        return apply(function, Array([[value] for value in self.measured]))

    def total(self) -> Any:
        if self.measured:
            return self.call("SUM")
        return sum(bare(value) for value in self.truths)

    def average(self) -> Any:
        if self.dates:
            return apply("AVERAGE", Array([[value] for value in self.dates]))
        count = len(self.measured) + len(self.truths)
        return divide(self.total(), count) if count and not self.durations else self._mean()

    def _mean(self) -> Any:
        return self.call("AVERAGE") if self.durations else 0

    def end(self, function: str) -> Any:
        if self.measured:
            return self.call(function)
        ends = sorted(self.chosen, key=lambda value: RANK(bare(value)))
        return (ends[0] if function == "MIN" else ends[-1]) if ends else 0

    def span(self) -> Any:
        low, high = bare(self.end("MIN")), bare(self.end("MAX"))
        return f"{low}…{high}" if isinstance(low, str) else high - low

    def product(self) -> Any:
        return 0 if self.chosen is self.dates or not self.measured else self.call("PRODUCT")

    def spread(self, function: str) -> Any:
        """Calculate what needs numbers that belong together."""
        if self.is_mixed or len(self.sound) != len(self.present):
            return NO_SUMMARY
        try:
            return self.call(function)
        except CalcError:
            return NO_SUMMARY


_SPREADS = {
    "median": "MEDIAN", "mode": "MODE", "stdev": "STDEV", "stdevp": "STDEVP", "variance": "VAR", "variancep": "VARP",
}  # fmt: skip


def summary_of(values: list[Any], summary: str) -> Any:
    """Return a summary of the values of a group, as the app shows it."""
    sample = _Sample(values)
    match summary:
        case "sum":
            return sample.total()
        case "average":
            return sample.average()
        case "minimum":
            return sample.end("MIN")
        case "maximum":
            return sample.end("MAX")
        case "range":
            return sample.span()
        case "product":
            return sample.product()
        case "count":
            return len(sample.present)
        case "count_rows":
            return len(values)
        case "count_blank":
            return len(values) - len(sample.present)
        case "count_numbers":
            return len(sample.sound) - len(sample.texts)
        case "count_unique":
            return len({_same(value) for value in sample.present})
        case "count_duplicates":
            return len(sample.present) - len({_same(value) for value in sample.present})
    return sample.spread(_SPREADS[summary]) if summary in _SPREADS else 0
