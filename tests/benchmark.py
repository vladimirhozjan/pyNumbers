"""How long common work takes: ``python tests/benchmark.py``."""

import time
from collections.abc import Callable
from io import BytesIO

import pynumbers as pn

ROWS = [[row, row * 0.5, f"row {row % 500}", row % 2 == 0, row] for row in range(20_000)]


def table(rows: list | tuple = (), **settings: object) -> pn.Table:
    return pn.Document().sheets[0].tables.add("T", rows, header_rows=0, **settings)


LARGE = table(ROWS).sheet.document.to_bytes()


def opened() -> pn.Table:
    return pn.Document(BytesIO(LARGE)).sheets[0].tables[0]


def edit_one_cell() -> None:
    made = opened()
    made["A5"] = 1
    made.sheet.document.to_bytes()


def formulas() -> None:
    made = table([[row, f"=A{row + 1}*2"] for row in range(5_000)])
    made.sheet.document.to_bytes()


def styles() -> None:
    made = table(size=(2_000, 1))
    for row in range(2_000):
        made[row, 0].set_style(bold=True)
    made.sheet.document.to_bytes()


def categories() -> None:
    made = table([[f"group {row % 50}", row] for row in range(5_000)])
    made.categories.group_by("A", summaries={"B": "sum"})
    made.sheet.document.to_bytes()


def calculate() -> None:
    made = table([[row, f'=XLOOKUP({4_999 - row},A,A)+SUMIF(A,">"&A{row + 1},A)'] for row in range(5_000)])
    made.sheet.document.calculate()


WORK: dict[str, Callable[[], object]] = {
    "new document": pn.Document,
    "write 100,000 cells and save": lambda: table(ROWS).sheet.document.to_bytes(),
    "open and read 100,000 cells": lambda: opened().values,
    "open, change one of 100,000 cells, save": edit_one_cell,
    "insert a row among 20,000": lambda: opened().rows.insert(10),
    "5,000 formulas": formulas,
    "2,000 cells styled one by one": styles,
    "categories over 5,000 rows": categories,
    "calculate 5,000 lookups and conditions": calculate,
}

if __name__ == "__main__":
    for name, work in WORK.items():
        times = []
        for _ in range(3):
            start = time.perf_counter()
            work()
            times.append(time.perf_counter() - start)
        print(f"{name:42}{min(times) * 1000:8.0f} ms")
