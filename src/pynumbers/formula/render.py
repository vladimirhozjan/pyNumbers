"""Formula record → text.

The record is a list of nodes in postfix order, so one pass with a stack gives
the text. Parentheses are nodes of their own, so no precedence is needed here.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..coordinates import column_name
from ..core.decimal128 import unpack_exact
from ..core.schema import token_kinds
from .functions import FUNCTION_NAMES, NEAREST
from .names import Names, NoNames, Uid

NODE = token_kinds()
WHOLE_COLUMN, WHOLE_ROW = 0x7FFF, 0x7FFFFFFF
REFERENCE_ERROR = "#REF!"

INFIX = {
    NODE["ADD"]: "+",
    NODE["SUBTRACT"]: "-",
    NODE["MULTIPLY"]: "*",
    NODE["DIVIDE"]: "/",
    NODE["POWER"]: "^",
    NODE["JOIN_TEXT"]: "&",
    NODE["GREATER"]: ">",
    NODE["GREATER_OR_EQUAL"]: ">=",
    NODE["LESS"]: "<",
    NODE["LESS_OR_EQUAL"]: "<=",
    NODE["EQUAL"]: "=",
    NODE["NOT_EQUAL"]: "<>",
    NODE["RANGE_BETWEEN_REFERENCES"]: ":",
}
PREFIX = {NODE["MINUS_SIGN"]: "-", NODE["PLUS_SIGN"]: "+"}
POSTFIX = {NODE["PERCENT"]: "%", NODE["SPILLED_RESULT"]: "#"}
# Spacing and scopes: they do not change what a formula means.
_SILENT = {
    NODE[n]
    for n in (
        "SPACE_AFTER",
        "SPACE_BEFORE",
        "BRANCH_BEGIN",
        "BRANCH_END",
        "LAMBDA_BEGIN",
        "LAMBDA_END",
    )
}


def uid_of(cf_uuid: Any) -> Uid:
    """Convert a CFUUID record to the (lower, upper) form."""
    return cf_uuid.word_2 << 32 | cf_uuid.word_1, cf_uuid.word_4 << 32 | cf_uuid.word_3


def render(formula: Any, row: int, column: int, names: Names | None = None) -> str:
    """Return the text of a ``Formula`` for the cell that holds it."""
    return "=" + _Renderer(row, column, names or NoNames()).run(formula.tokens.tokens)


class _Renderer:
    def __init__(self, row: int, column: int, names: Names) -> None:
        self.row, self.column, self.names = row, column, names
        self.stack: list[str] = []
        self.symbols: dict[int, str] = {}
        self.scopes: list[list[str]] = []

    def run(self, nodes: Any) -> str:
        # A lambda names its parameters after its body: collect the names first.
        for node in nodes:
            if node.kind == NODE["LAMBDA"]:
                idents = node.names
                for i, name in enumerate(idents.names):
                    self.symbols[idents.field_2 + i] = name
        stack = self.stack
        for node in nodes:
            kind = node.kind
            if kind in _SILENT:
                continue
            if kind in INFIX:
                right = stack.pop()
                stack[-1] += INFIX[kind] + right
            elif kind in PREFIX:
                stack[-1] = PREFIX[kind] + stack[-1]
            elif kind in POSTFIX:
                stack[-1] += POSTFIX[kind]
            elif kind in _HANDLERS:
                _HANDLERS[kind](self, node)
            else:
                stack.append(REFERENCE_ERROR)
        return stack[-1] if stack else ""

    def _take(self, count: int) -> list[str]:
        if not count:
            return []
        items = self.stack[-count:]
        del self.stack[-count:]
        return items

    # -- values ---------------------------------------------------------------

    def _number(self, node: Any) -> None:
        if node.HasField("decimal_high"):
            low, high = node.decimal_low, node.decimal_high
            value = unpack_exact((high << 64 | low).to_bytes(16, "little"))
            text = f"{value:f}" if -20 < value.adjusted() < 20 else str(value).replace("E+", "E")
        else:
            text = repr(node.number).removesuffix(".0")
        self.stack.append(text)

    def _string(self, node: Any) -> None:
        self.stack.append('"' + node.text.replace('"', '""') + '"')

    def _boolean(self, node: Any) -> None:
        self.stack.append("TRUE" if node.yes_no or node.field_10 else "FALSE")

    def _date(self, node: Any) -> None:
        self.stack.append(f"DATE(2001,1,1)+DURATION(0,0,0,0,{node.date:g})")

    def _duration(self, node: Any) -> None:
        self.stack.append(f"DURATION(0,0,0,0,{node.duration:g})")

    def _array(self, node: Any) -> None:
        width = node.array_columns
        items = self._take(width * node.array_rows)
        rows = (",".join(items[i : i + width]) for i in range(0, len(items), width or 1))
        self.stack.append("{" + ";".join(rows) + "}")

    # -- calls ----------------------------------------------------------------

    def _function(self, node: Any) -> None:
        if node.function == NEAREST and node.argument_count == 1:
            self.stack.append(f"@{self.stack.pop()}")
            return
        name = FUNCTION_NAMES.get(node.function, f"FUNCTION.{node.function}")
        self.stack.append(f"{name}({','.join(self._take(node.argument_count))})")

    def _unknown_function(self, node: Any) -> None:
        args = self._take(node.unknown_function_argument_count)
        self.stack.append(f"{node.unknown_function}({','.join(args)})")

    def _list(self, node: Any) -> None:
        self.stack.append(f"({','.join(self._take(node.field_13))})")

    def _let(self, node: Any) -> None:
        name = node.name
        self.symbols[node.name_number] = name
        binding = [name, self.stack.pop()]
        if node.continues_let and self.scopes:
            self.scopes[-1] += binding
            self.scopes.append([])
        else:
            self.scopes.append(binding)

    def _end_scope(self, _node: Any) -> None:
        bindings = self.scopes.pop() if self.scopes else []
        if bindings:
            self.stack.append(f"LET({','.join([*bindings, self.stack.pop()])})")

    def _variable(self, node: Any) -> None:
        self.stack.append(self.symbols.get(node.name_number, f"var{node.name_number}"))

    def _lambda(self, node: Any) -> None:
        names = list(node.names.names)
        self.stack.append(f"LAMBDA({','.join([*names, self.stack.pop()])})")

    # -- references -----------------------------------------------------------

    def _prefix(self, node: Any) -> str | None:
        """Return ``Table::`` for a reference to another table, or None if that table is gone."""
        if not node.HasField("table"):
            return ""
        name = self.names.table_name(uid_of(node.table.uuid))
        return name + "::" if name else name

    def _column_text(self, value: int, absolute: bool) -> str | None:
        index = value if absolute else value + self.column
        return None if index < 0 else ("$" if absolute else "") + column_name(index)

    def _row_text(self, value: int, absolute: bool) -> str | None:
        index = value if absolute else value + self.row
        return None if index < 0 else ("$" if absolute else "") + str(index + 1)

    def _cell(self, node: Any) -> None:
        prefix = self._prefix(node)
        parts: list[str | None] = [prefix]
        has_column, has_row = node.HasField("column"), node.HasField("row")
        if has_column:
            parts.append(self._column_text(node.column.column, node.column.absolute))
        if has_row:
            row = self._row_text(node.row.row, node.row.absolute)
            parts.append(row if has_column else f"{row}:{row}")
        self.stack.append(REFERENCE_ERROR if None in parts else "".join(parts))  # type: ignore[arg-type]

    def _covered(self, node: Any) -> None:
        covered, fixed = node.range, node.absolute
        begin_column, end_column = _ends(
            covered,
            "column",
            fixed.first_column,
            fixed.last_column,
            WHOLE_COLUMN,
        )
        begin_row, end_row = _ends(
            covered,
            "row",
            fixed.first_row,
            fixed.last_row,
            WHOLE_ROW,
        )
        corners = []
        for column, row in (
            ((begin_column, fixed.first_column), (begin_row, fixed.first_row)),
            ((end_column, fixed.last_column), (end_row, fixed.last_row)),
        ):
            corners.append("" if column[0] is None else self._column_text(*column))  # type: ignore[arg-type]
            corners.append("" if row[0] is None else self._row_text(*row))  # type: ignore[arg-type]
        prefix = self._prefix(node)
        if prefix is None or None in corners or not any(corners):
            self.stack.append(REFERENCE_ERROR)
        else:
            self.stack.append(f"{prefix}{corners[0]}{corners[1]}:{corners[2]}{corners[3]}")

    def _category(self, node: Any) -> None:
        self.stack.append(self.names.group_text(node.group_value.address) or REFERENCE_ERROR)


def spans(area: Any, axis: str) -> tuple[list[Any], list[Any]]:
    """Return what a range holds for an axis: offsets from the cell of the formula, and fixed places."""
    offsets, fixed = f"{axis}_offsets", f"{axis}s"
    return (
        [getattr(area, offsets)] if area.HasField(offsets) else [],
        [getattr(area, fixed)] if area.HasField(fixed) else [],
    )


def _ends(area: Any, axis: str, begin_absolute: bool, end_absolute: bool, whole: int) -> tuple[int | None, int | None]:
    """Return both ends of a range on one axis; None on an axis that is taken whole."""
    relative, absolute = spans(area, axis)
    if absolute and absolute[0].first == whole:
        return None, None

    def last(item: Any) -> int:
        return item.last if item.HasField("last") else item.first

    begin = (absolute if begin_absolute else relative) or absolute or relative
    end = (absolute if end_absolute else relative) or absolute or relative
    return (begin[0].first, last(end[-1])) if begin and end else (None, None)


_HANDLERS: dict[int, Callable[[_Renderer, Any], None]] = {
    NODE["NUMBER"]: _Renderer._number,
    NODE["TEXT"]: _Renderer._string,
    NODE["YES_NO"]: _Renderer._boolean,
    NODE["DATE"]: _Renderer._date,
    NODE["DURATION"]: _Renderer._duration,
    NODE["ARRAY"]: _Renderer._array,
    NODE["EMPTY_ARGUMENT"]: lambda self, _node: self.stack.append(""),
    NODE["EMPTY_ARGUMENT_IN_TEMPLATES"]: lambda self, _node: self.stack.append(
        ""
    ),  # A left out argument in documents of old versions.
    NODE["FUNCTION"]: _Renderer._function,
    NODE["UNKNOWN_FUNCTION"]: _Renderer._unknown_function,
    NODE["PARENTHESES"]: _Renderer._list,
    NODE["LET_NAME"]: _Renderer._let,
    NODE["LET_END"]: _Renderer._end_scope,
    NODE["NAME"]: _Renderer._variable,
    NODE["LAMBDA"]: _Renderer._lambda,
    NODE["CELL"]: _Renderer._cell,
    NODE["RANGE"]: _Renderer._covered,
    NODE["GROUP_VALUE"]: _Renderer._category,
}
