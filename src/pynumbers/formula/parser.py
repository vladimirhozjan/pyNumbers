"""Text → formula record.

A precedence-climbing parser that writes nodes in postfix order as it goes.
Syntax is that of Numbers with English separators: ``,`` between arguments and
columns, ``;`` between array rows, ``.`` as the decimal point.
"""

from __future__ import annotations

import re
from decimal import Decimal
from difflib import get_close_matches
from typing import Any, NoReturn

from ..coordinates import MAX_COLUMNS, Area, column_index
from ..core.decimal128 import split
from ..core.schema import new
from ..errors import FormulaError
from .functions import FUNCTION_IDS, LAZY_ARGUMENTS, NEAREST
from .names import Names, NoNames, Uid
from .references import SPILLED
from .render import NODE, WHOLE_COLUMN, WHOLE_ROW

# operator → (binding strength, node). All binary operators group to the left.
_BINARY = {
    "=": (1, "EQUAL"),
    "<>": (1, "NOT_EQUAL"),
    "≠": (1, "NOT_EQUAL"),
    "<": (1, "LESS"),
    ">": (1, "GREATER"),
    "<=": (1, "LESS_OR_EQUAL"),
    "≤": (1, "LESS_OR_EQUAL"),
    ">=": (1, "GREATER_OR_EQUAL"),
    "≥": (1, "GREATER_OR_EQUAL"),
    "&": (2, "JOIN_TEXT"),
    "+": (3, "ADD"),
    "-": (3, "SUBTRACT"),
    "−": (3, "SUBTRACT"),
    "*": (4, "MULTIPLY"),
    "×": (4, "MULTIPLY"),
    "/": (4, "DIVIDE"),
    "÷": (4, "DIVIDE"),
    "^": (5, "POWER"),
    ":": (7, "RANGE_BETWEEN_REFERENCES"),
}
_OPERATOR = re.compile(r"<>|<=|>=|[=<>≠≤≥&+\-−*×/÷^:]")
_SPACE = re.compile(r"\s*")
_NUMBER = re.compile(r"(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?(?![\w])")
_STRING = re.compile(r'"((?:[^"]|"")*)"')
_CALL = re.compile(r"([^\W\d][\w.]*)\s*\(")
_NAME = r"(?:'(?:[^']|'')+'|[^\W\d](?:[\w .?!]*[\w.?!])?)"
_TABLE = re.compile(rf"(?:({_NAME})\s*::\s*)?({_NAME})\s*::\s*")
_CORNER = r"(\$?)([A-Za-z]{1,3})(\$?)([1-9]\d*)"
_END = r"(?![\w.(])"
_CELLS = re.compile(rf"{_CORNER}(?:\s*:\s*{_CORNER})?{_END}")
_COLUMNS = re.compile(rf"(\$?)([A-Za-z]{{1,3}})(?:\s*:\s*(\$?)([A-Za-z]{{1,3}}))?{_END}")
_ROWS = re.compile(rf"(\$?)([1-9]\d*)\s*:\s*(\$?)([1-9]\d*){_END}")
_WORD = re.compile(_NAME)
# A group of categories: a column and a value, perhaps after a table, and then the values of the levels below.
_PART = r"(?:'(?:[^']|'')+'|\w[\w.?!]*)"
_GROUP_WORD, _GROUP_WORD_OR_NAME = re.compile(_PART), re.compile(rf"{_NAME}|{_PART}")
_SUMMARY = r"(?:\s*\([A-Z][A-Za-z ]*\))?"
_GROUPS = [
    re.compile(rf"{table}(\$?{_PART}(?: +\$?{_PART})+)((?:\s*::\s*\$?(?:{_NAME}|{_PART}))*){_SUMMARY}")
    for table in ("", rf"({_NAME})\s*::\s*", rf"({_NAME})\s*::\s*({_NAME})\s*::\s*")
]


def parse(text: str, row: int, column: int, names: Names | None = None) -> Any:
    """Parse a formula for the cell that will hold it. Return a ``Formula``."""
    parser = _Parser(text.removeprefix("="), row, column, names or NoNames())
    parser.expression(0)
    if parser.pos < len(parser.text):
        parser.fail("unexpected text")
    formula = new("Formula")
    formula.tokens.tokens.extend(parser.nodes)
    return formula


class _Parser:
    def __init__(self, text: str, row: int, column: int, names: Names) -> None:
        self.text, self.pos = text, 0
        self.row, self.column, self.names = row, column, names
        self.nodes: list[Any] = []
        self.scope: dict[str, int] = {}
        self.symbols = 0
        self.skip_space()

    # -- scanning -------------------------------------------------------------

    def fail(self, reason: str) -> NoReturn:
        raise FormulaError(f"{reason} at position {self.pos + 1} in formula: ={self.text}")

    def skip_space(self) -> None:
        self.pos = _SPACE.match(self.text, self.pos).end()  # type: ignore[union-attr]

    def match(self, pattern: re.Pattern[str]) -> re.Match[str] | None:
        found = pattern.match(self.text, self.pos)
        if found:
            self.pos = found.end()
            self.skip_space()
        return found

    def accept(self, char: str) -> bool:
        if self.text.startswith(char, self.pos):
            self.pos += len(char)
            self.skip_space()
            return True
        return False

    def expect(self, char: str) -> None:
        if not self.accept(char):
            if self.text.startswith(";", self.pos):
                self.fail("separate arguments with a comma, not a semicolon,")
            is_end = self.pos >= len(self.text)
            self.fail("a closing bracket is missing" if is_end else f"expected {char!r}")

    def emit(self, kind: str, **fields: Any) -> Any:
        node = new(
            "FormulaToken",
            kind=NODE[kind],
            **fields,
        )
        self.nodes.append(node)
        return node

    # -- grammar --------------------------------------------------------------

    def expression(self, strength: int) -> None:
        self.operand()
        while True:
            found = _OPERATOR.match(self.text, self.pos)
            if not found or _BINARY[found[0]][0] <= strength:
                return
            level, kind = _BINARY[found[0]]
            self.pos = found.end()
            self.skip_space()
            self.expression(level)
            self.emit(kind)

    def operand(self) -> None:
        if self.pos >= len(self.text):
            self.fail("the formula ends too early")
        if self.accept("-") or self.accept("−"):
            self.expression(6)
            self.emit("MINUS_SIGN")
        elif self.accept("+"):
            self.expression(6)
            self.emit("PLUS_SIGN")
        elif self.accept("@"):
            self.expression(6)
            self.emit("FUNCTION", function=NEAREST, argument_count=1)
        elif self.accept("("):
            count = 1
            self.expression(0)
            while self.accept(","):
                self.expression(0)
                count += 1
            self.expect(")")
            self.emit("PARENTHESES", field_13=count)
        elif self.accept("{"):
            self.array()
        elif found := self.match(_STRING):
            self.emit("TEXT", text=found[1].replace('""', '"'))
        else:
            self.atom()
        while True:
            if self.accept("%"):
                self.emit("PERCENT")
            elif self.text.startswith("#", self.pos) and not self.text.startswith("#REF!", self.pos):
                self.accept("#")
                self.emit("SPILLED_RESULT")
            else:
                return

    def atom(self) -> None:
        if self.accept("#REF!"):
            self.emit(
                "MISSING_REFERENCE",
                column={"column": WHOLE_COLUMN, "absolute": False},
                row={"row": WHOLE_ROW, "absolute": False},
                absolute=_fixed(False, False, False, False),
            )
        elif found := self.match(_CALL):
            self.call(found[1].upper())
        elif self.variable() or self.group() or self.reference():
            return
        elif found := self.match(_NUMBER):
            value = Decimal(found[0])
            low, high = split(value)
            self.emit(
                "NUMBER",
                number=float(value),
                decimal_low=low,
                decimal_high=high,
            )
        else:
            if "!" in self.text[self.pos :]:
                self.fail("write Sheet::Table::B2 for a cell elsewhere, without '!',")
            self.fail("cannot read this name or value")

    def array(self) -> None:
        rows, width, count = 1, None, 0
        while True:
            self.expression(0)
            count += 1
            if self.accept(","):
                continue
            if width is not None and count != width:
                self.fail("array rows must have the same length")
            width, count = count, 0
            if not self.accept(";"):
                break
            rows += 1
        self.expect("}")
        self.emit("ARRAY", array_columns=width, array_rows=rows)

    def variable(self) -> bool:
        found = _WORD.match(self.text, self.pos)
        if not found:
            return False
        word = found[0]
        name = word.upper()
        if name in ("TRUE", "FALSE"):
            self.emit("YES_NO", yes_no=name == "TRUE")
        elif name in self.scope:
            self.emit("NAME", name_number=self.scope[name])
        else:
            return False
        self.pos = found.end()
        self.skip_space()
        return True

    # -- calls ----------------------------------------------------------------

    def call(self, name: str) -> None:
        if name == "LET":
            self.let()
            return
        if name == "LAMBDA":
            self.lambda_()
            return
        lazy = LAZY_ARGUMENTS.get(name)
        count = 0
        while not self.accept(")"):
            if count:
                self.expect(",")
            wrap = lazy is not None and count >= lazy
            if wrap:
                self.emit("BRANCH_BEGIN")
            if self.text.startswith((",", ")"), self.pos):
                self.emit("EMPTY_ARGUMENT")
            else:
                self.expression(0)
            if wrap:
                self.emit("BRANCH_END")
            count += 1
        index = FUNCTION_IDS.get(name)
        if index is None:
            near = get_close_matches(name, FUNCTION_IDS, 1)
            self.fail(f"Numbers has no function {name}" + (f"; did you mean {near[0]}?" if near else ""))
        self.emit("FUNCTION", function=index, argument_count=count)

    def new_symbol(self, name: str) -> int:
        self.symbols += 1
        self.scope[name.upper()] = self.symbols
        return self.symbols

    def let(self) -> None:
        outer, depth = dict(self.scope), 0
        while True:
            start = self.pos
            found = self.match(_WORD)
            if not found or not self.accept(","):
                self.pos = start
                break
            self.expression(0)
            symbol = self.new_symbol(found[0])
            self.emit("LET_NAME", name=found[0], continues_let=depth > 0, name_number=symbol)
            depth += 1
            self.expect(",")
        if not depth:
            self.fail("LET needs a name, a value and an expression")
        self.expression(0)
        self.expect(")")
        for _ in range(depth):
            self.emit("LET_END")
        self.scope = outer

    def apply(self, start: int) -> None:
        """Read the arguments after a LAMBDA. They are stored before it, as those of LAMBDA.APPLY."""
        body = self.nodes[start:]
        del self.nodes[start:]
        count = 1
        while not self.accept(")"):
            if count > 1:
                self.expect(",")
            self.expression(0)
            count += 1
        self.nodes += body
        self.emit("FUNCTION", function=FUNCTION_IDS["LAMBDA.APPLY"], argument_count=count)

    def lambda_(self) -> None:
        start_of_lambda = len(self.nodes)
        outer, params = dict(self.scope), []
        while True:
            start = self.pos
            found = self.match(_WORD)
            if not found or not self.accept(","):
                self.pos = start
                break
            params.append(found[0])
        symbols = [self.new_symbol(p) for p in params]
        self.emit("LAMBDA_BEGIN")
        self.expression(0)
        self.emit("LAMBDA_END")
        self.expect(")")
        idents: dict[str, Any] = {"names": params}
        if symbols:
            idents["field_2"] = symbols[0]
        self.emit("LAMBDA", names=idents)
        self.scope = outer
        if self.accept("("):
            self.apply(start_of_lambda)

    # -- references -----------------------------------------------------------

    def group(self) -> bool:
        """Read a group of categories: ``Data::Price North::Paper``, with or without its summary at the end."""
        for pattern in _GROUPS:
            found = pattern.match(self.text, self.pos)
            if not found:
                continue
            *tables, words, deeper = found.groups()
            sheet, table = [None, None, *map(_unquote, tables)][-2:]
            parts = [_unquote(part) or "" for part in _GROUP_WORD.findall(words)]
            path = [_unquote(part) or "" for part in _GROUP_WORD_OR_NAME.findall(deeper)]
            for cut in range(1, len(parts)):
                reference = self.names.group(sheet, table, " ".join(parts[:cut]), [" ".join(parts[cut:]), *path])
                if reference is not None:
                    self.pos = found.end()
                    self.skip_space()
                    self.emit("GROUP_VALUE", group_value={"address": reference})
                    return True
        return False

    def reference(self) -> bool:
        start = self.pos
        uid: Uid | None = None
        extra: dict[str, Any] = {}
        found = self.match(_TABLE)
        if found:
            sheet, table = (_unquote(part) for part in found.groups())
            uid = self.names.table_uid(sheet, table)  # type: ignore[arg-type]
            if uid is None:
                self.pos = start
                self.fail(f"no table named {table!r}")
            extra["table"] = {"uuid": cf_uuid(uid)}  # type: ignore[arg-type]
        found = _CELLS.match(self.text, self.pos)
        if found and (found[1] or column_index(found[2]) < MAX_COLUMNS):  # Otherwise it is a header such as Row2.
            self.match(_CELLS)
            a_col, a, a_row, one, b_col, b, b_row, two = found.groups()
            begin = (column_index(a), bool(a_col)), (int(one) - 1, bool(a_row))
            if b is None:
                self.cell(begin[0], begin[1], extra)
            else:
                self.range(begin, ((column_index(b), bool(b_col)), (int(two) - 1, bool(b_row))), extra)
        elif found := self.match(_ROWS):
            a_abs, a, b_abs, b = found.groups()
            if a == b and a_abs == b_abs:
                self.cell(None, (int(a) - 1, bool(a_abs)), extra)
            else:
                self.range((None, (int(a) - 1, bool(a_abs))), (None, (int(b) - 1, bool(b_abs))), extra)
        elif not self.header(uid, extra):
            if not (found := self.match(_COLUMNS)):
                if uid is None and self.header_elsewhere():
                    return True
                self.pos = start
                return False
            a_abs, a, b_abs, b = found.groups()
            if b is None:
                self.cell((column_index(a), bool(a_abs)), None, extra)
            else:
                self.range(((column_index(a), bool(a_abs)), None), ((column_index(b), bool(b_abs)), None), extra)
        return True

    def header_elsewhere(self) -> bool:
        """Read header text that is found in one other table only."""
        found = _WORD.match(self.text, self.pos)
        place = found and self.names.header_elsewhere(_unquote(found[0]) or "")
        if not found or not place:
            return False
        uid, row, column = place
        extra = {"table": {"uuid": cf_uuid(uid)}}
        self.cell(None if column is None else (column, False), None if row is None else (row, False), extra)
        self.pos = found.end()
        self.skip_space()
        return True

    def header(self, uid: Uid | None, extra: dict[str, Any]) -> bool:
        """Read a reference by header text: ``Price``, ``Row 1`` or ``Price Row 1``."""
        found = _WORD.match(self.text, self.pos)
        if not found:
            return False
        words = _unquote(found[0])
        place = self.names.header(uid, words)  # type: ignore[arg-type]
        for cut in (m.start() for m in re.finditer(" ", words or "")):
            if place is not None:
                break
            first = self.names.header(uid, words[:cut])  # type: ignore[index]
            second = self.names.header(uid, words[cut + 1 :])  # type: ignore[index]
            if first and second and (first[0] is None) != (second[0] is None):
                place = (
                    (first[0] if first[0] is not None else second[0]),
                    (first[1] if first[1] is not None else second[1]),
                )
        if place is None:
            return False
        row, column = place
        self.cell(None if column is None else (column, False), None if row is None else (row, False), extra)
        self.pos = found.end()
        self.skip_space()
        return True

    def cell(self, column: tuple[int, bool] | None, row: tuple[int, bool] | None, extra: dict[str, Any]) -> None:
        fields = dict(extra)
        if column:
            index, absolute = column
            fields["column"] = {"column": index if absolute else index - self.column, "absolute": absolute}
        if row:
            index, absolute = row
            fields["row"] = {"row": index if absolute else index - self.row, "absolute": absolute}
        self.emit("CELL", **fields)

    def range(self, begin: Any, end: Any, extra: dict[str, Any]) -> None:
        covered: dict[str, Any] = {"field_5": 1}
        fixed = []
        for axis, position, host, whole in (
            ("column", 0, self.column, WHOLE_COLUMN),
            ("row", 1, self.row, WHOLE_ROW),
        ):
            first, last = begin[position], end[position]
            if first is None:
                covered[f"{axis}s"] = {"first": whole}
                fixed.append((False, False))
                continue
            if first[1] == last[1] and first[0] > last[0]:
                first, last = last, first
            fixed.append((first[1], last[1]))
            if first[1] == last[1]:
                shift = 0 if first[1] else host
                span = {"first": first[0] - shift}
                if last[0] != first[0]:
                    span["last"] = last[0] - shift
                covered[f"{axis}s" if first[1] else f"{axis}_offsets"] = span
            else:
                for index, absolute in (first, last):
                    key = f"{axis}s" if absolute else f"{axis}_offsets"
                    covered[key] = {"first": index if absolute else index - host}
        columns, rows = fixed
        self.emit(
            "RANGE",
            **extra,
            absolute=_fixed(rows[0], columns[0], rows[1], columns[1]),
            range=covered,
        )


def _unquote(name: str | None) -> str | None:
    if name and name.startswith("'"):
        return name[1:-1].replace("''", "'")
    return name


def _fixed(begin_row: bool, begin_column: bool, end_row: bool, end_column: bool) -> dict[str, bool]:
    return {
        "first_row": begin_row,
        "first_column": begin_column,
        "last_row": end_row,
        "last_column": end_column,
    }


def cf_uuid(uid: Uid) -> dict[str, int]:
    """Convert (lower, upper) to the fields of a CFUUID record."""
    lower, upper = uid
    mask = 0xFFFFFFFF
    return {
        "word_1": lower & mask,
        "word_2": lower >> 32,
        "word_3": upper & mask,
        "word_4": upper >> 32,
    }


def spilled_formula(row: int, column: int) -> Any:
    """Return what the app stores in a cell that the formula in the given cell fills."""
    parser = _Parser("", 0, 0, NoNames())
    parser.cell((column, True), (row, True), {})
    parser.emit("FUNCTION", function=SPILLED, argument_count=1)
    formula = new("Formula")
    formula.tokens.tokens.extend(parser.nodes)
    return formula


def area_formula(area: Area, table: Uid) -> Any:
    """Return the formula with which Numbers stores a merged area: ``SUM`` of the block."""
    parser = _Parser("", 0, 0, NoNames())
    extra = {"table": {"uuid": cf_uuid(table)}}
    begin = (area.left, True), (area.top, True)
    parser.range(begin, ((area.right, True), (area.bottom, True)), extra)
    parser.emit("FUNCTION", function=FUNCTION_IDS["SUM"], argument_count=1)
    formula = new("Formula")
    formula.tokens.tokens.extend(parser.nodes)
    return formula
