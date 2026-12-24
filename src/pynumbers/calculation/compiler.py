"""Formula record → a Python function that calculates it.

The nodes are in postfix order, so one pass with a stack of functions is enough. The result
does not depend on the cell: cells that share a formula share the function too.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any

from ..core.decimal128 import unpack_exact
from ..formula.functions import FUNCTION_NAMES, NEAREST
from ..formula.references import precedent_of
from ..formula.render import NODE
from ..values import from_seconds
from . import values as v
from .functions import FUNCTIONS
from .scope import Lambda, Reference, Scope, Union, single, value_of
from .values import OMITTED, Array, CalcError, NeedsApp, broadcast

Code = Callable[[Scope], Any]
Finder = Callable[[Any], Any]

_BINARY = {
    NODE["ADD"]: v.add,
    NODE["SUBTRACT"]: v.subtract,
    NODE["MULTIPLY"]: v.multiply,
    NODE["DIVIDE"]: v.divide,
    NODE["POWER"]: v.power,
    NODE["JOIN_TEXT"]: v.join,
    NODE["EQUAL"]: v.equal,
    NODE["NOT_EQUAL"]: lambda a, b: not v.equal(a, b),
    NODE["LESS"]: lambda a, b: v.order(a, b) < 0,
    NODE["LESS_OR_EQUAL"]: lambda a, b: v.order(a, b) <= 0,
    NODE["GREATER"]: lambda a, b: v.order(a, b) > 0,
    NODE["GREATER_OR_EQUAL"]: lambda a, b: v.order(a, b) >= 0,
}
_UNARY = {NODE["MINUS_SIGN"]: v.negate, NODE["PERCENT"]: v.percent}
_SILENT = {
    NODE[name]
    for name in (
        "SPACE_AFTER", "SPACE_BEFORE", "PLUS_SIGN",
        "BRANCH_BEGIN", "BRANCH_END", "LAMBDA_BEGIN", "LAMBDA_END",
    )
}  # fmt: skip
_REFERENCES = {NODE["CELL"], NODE["RANGE"], NODE["TESTED_CELL"]}


def compile_formula(formula: Any, find_table: Finder) -> Code:
    """Return a function of a :class:`Scope`. ``find_table`` gives the cells of a table by its UUID."""
    stack: list[Code] = []
    bindings: list[tuple[int, Code]] = []

    def take(count: int) -> list[Code]:
        items = stack[len(stack) - count :]
        del stack[len(stack) - count :]
        return items

    for node in formula.tokens.tokens:
        kind = node.kind
        if kind in _SILENT:
            continue
        if kind in _BINARY:
            right = stack.pop()
            stack.append(_binary(_BINARY[kind], stack.pop(), right))
        elif kind in _UNARY:
            stack.append(_unary(_UNARY[kind], stack.pop()))
        elif kind in _REFERENCES:
            stack.append(_reference(node, find_table))
        elif kind == NODE["FUNCTION"]:
            index = node.function
            name = "@" if index == NEAREST else FUNCTION_NAMES.get(index, "?")
            stack.append(_call(name, take(node.argument_count)))
        elif kind == NODE["PARENTHESES"]:
            items = take(node.field_13)
            stack.append(items[0] if len(items) == 1 else _union(items))
        elif kind == NODE["ARRAY"]:
            width = node.array_columns
            stack.append(_array(take(width * node.array_rows), width))
        elif kind == NODE["LET_NAME"]:
            bindings.append((node.name_number, stack.pop()))
        elif kind == NODE["LET_END"]:
            stack.append(_let(*bindings.pop(), stack.pop()))
        elif kind == NODE["NAME"]:
            stack.append(_variable(node.name_number))
        elif kind == NODE["LAMBDA"]:
            idents = node.names
            symbols = [idents.field_2 + i for i in range(len(idents.names))]
            stack.append(_lambda(symbols, stack.pop()))
        elif kind == NODE["RANGE_BETWEEN_REFERENCES"]:
            right = stack.pop()
            stack.append(_combine(stack.pop(), right))
        elif kind == NODE["GROUP_VALUE"]:
            stack.append(_group(node.group_value.address))
        elif kind == NODE["SPILLED_RESULT"]:
            stack.append(_spill(stack.pop()))
        else:
            stack.append(_constant(node, kind))
    return stack[-1]


def _constant(node: Any, kind: int) -> Code:
    if kind == NODE["NUMBER"]:
        if node.HasField("decimal_high"):
            low, high = node.decimal_low, node.decimal_high
            exact = unpack_exact((high << 64 | low).to_bytes(16, "little"))
        else:
            exact = v.decimal(node.number)
        value: Any = int(exact) if exact == exact.to_integral_value() and exact.adjusted() < 30 else exact
    elif kind == NODE["TEXT"]:
        value = node.text
    elif kind == NODE["YES_NO"]:
        value = node.yes_no
    elif kind == NODE["DATE"]:
        value = from_seconds(node.date)
    elif kind == NODE["DURATION"]:
        value = dt.timedelta(seconds=node.duration)
    elif kind in (NODE["EMPTY_ARGUMENT"], NODE["EMPTY_ARGUMENT_IN_TEMPLATES"]):
        value = OMITTED
    else:
        return _failing(CalcError("the formula refers to cells that are gone"))
    return lambda _scope: value


def _group(reference: Any) -> Code:
    return lambda scope: scope.book.group(reference)


def _failing(error: Exception) -> Code:
    def run(_scope: Scope) -> Any:
        raise error

    return run


def _reader(code: Code) -> Code:
    """Read values at once where a reference itself is not needed."""
    direct = getattr(code, "read", None)
    return direct or (lambda scope: value_of(code(scope)))


def _binary(operation: Callable[[Any, Any], Any], left: Code, right: Code) -> Code:
    left, right = _reader(left), _reader(right)

    def run(scope: Scope) -> Any:
        a, b = left(scope), right(scope)
        if type(a) is Array or type(b) is Array:
            return broadcast(operation, (a, b))
        return operation(a, b)

    return run


def _unary(operation: Callable[[Any], Any], operand: Code) -> Code:
    operand = _reader(operand)

    def run(scope: Scope) -> Any:
        value = operand(scope)
        return value.map(operation) if type(value) is Array else operation(value)

    return run


def _reference(node: Any, find_table: Finder) -> Code:
    # What the node reads from the first cell; the shift of a relative end is seen by moving that cell.
    base, moved = precedent_of(node, 0, 0), precedent_of(node, 1, 1)
    assert base is not None and moved is not None
    ends = [
        (first, None if first is None else second - first) for first, second in zip(base[1:], moved[1:], strict=True)
    ]
    (top, down), (left, across), (bottom, down_2), (right, across_2) = ends
    table = None if base.table is None else find_table(base.table)
    if base.table is not None and table is None:
        return _failing(CalcError("the formula refers to a table that is gone"))

    def run(scope: Scope) -> Reference:
        row, column = scope.row, scope.column
        rows = (None, None) if top is None else (top + down * row, bottom + down_2 * row)
        columns = (None, None) if left is None else (left + across * column, right + across_2 * column)
        if rows[0] is not None and rows[0] > rows[1]:
            rows = rows[::-1]
        if columns[0] is not None and columns[0] > columns[1]:
            columns = columns[::-1]
        return Reference(table or scope.cells, rows[0], columns[0], rows[1], columns[1])

    if None in (top, left) or node.kind == NODE["RANGE"]:
        return run

    def read(scope: Scope) -> Any:
        cells = table or scope.cells
        row, column = top + down * scope.row, left + across * scope.column
        if not (0 <= row < cells.rows and 0 <= column < cells.columns):
            raise CalcError("the reference is outside the table")
        value = cells.read(row, column)
        if isinstance(value, CalcError):
            raise value
        return value

    run.read = read  # type: ignore[attr-defined]
    return run


def _call(name: str, args: list[Code]) -> Code:
    function = FUNCTIONS.get(name)
    if function is None:
        return _failing(NeedsApp(name))
    return function(name, args, _reader)


def apply(name: str, values: Array) -> Any:
    """Return what a function makes of values that are there already."""
    return FUNCTIONS[name](name, [lambda _scope: values], _reader)(None)  # type: ignore[arg-type]


def _union(items: list[Code]) -> Code:
    def run(scope: Scope) -> Union:
        parts: list[Reference] = []
        for item in items:
            found = item(scope)
            if type(found) not in (Reference, Union):
                raise CalcError("only ranges can stand in a list")
            parts += [found] if type(found) is Reference else found.parts
        return Union(parts)

    return run


def _array(items: list[Code], width: int) -> Code:
    readers = [_reader(item) for item in items]

    def one(scope: Scope, reader: Code) -> Any:
        try:
            return single(reader(scope))
        except CalcError as error:
            return error

    def run(scope: Scope) -> Array:
        cells = [one(scope, reader) for reader in readers]
        return Array([cells[i : i + width] for i in range(0, len(cells), width)])

    return run


def _let(symbol: int, value: Code, body: Code) -> Code:
    def run(scope: Scope) -> Any:
        try:
            bound = value(scope)
        except CalcError as error:
            bound = error
        return body(scope.bind({symbol: bound}))

    return run


def _variable(symbol: int) -> Code:
    def run(scope: Scope) -> Any:
        value = scope.names.get(symbol, OMITTED)
        if isinstance(value, CalcError):
            raise value
        return value

    return run


def _lambda(symbols: list[int], body: Code) -> Code:
    return lambda scope: Lambda(scope, symbols, body)


def _combine(left: Code, right: Code) -> Code:
    def run(scope: Scope) -> Reference:
        a, b = left(scope), right(scope)
        if type(a) is not Reference or type(b) is not Reference or a.cells is not b.cells:
            raise CalcError("two references in one table are needed")
        top, bottom = min(a.top, b.top), max(a.bottom, b.bottom)
        first, last = min(a.left, b.left), max(a.right, b.right)
        if a.whole_columns and b.whole_columns:
            return Reference(a.cells, None, first, None, last)
        if a.whole_rows and b.whole_rows:
            return Reference(a.cells, top, None, bottom, None)
        return Reference(a.cells, top, first, bottom, last)

    return run


def _spill(operand: Code) -> Code:
    def run(scope: Scope) -> Reference:
        start = operand(scope)
        if type(start) is not Reference or start.height * start.width != 1:
            raise CalcError("# needs one cell before it")
        height, width = scope.book.spill(start.cells, start.top, start.left)
        return start.part(0, 0, height, width)

    return run
