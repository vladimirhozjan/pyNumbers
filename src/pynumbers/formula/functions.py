"""Function names and the identifiers that Numbers uses for them."""

from __future__ import annotations

import json
from importlib.resources import files

NEAREST = 339  # The @ before a range: its cell in the same row or column.
FUNCTION_IDS: dict[str, int] = json.loads((files("pynumbers.formula") / "functions.json").read_text("utf-8"))
FUNCTION_NAMES: dict[int, str] = {v: k for k, v in FUNCTION_IDS.items()}

# These functions evaluate an argument only when they need it. Numbers wraps
# each such argument in a branch. The value is the first wrapped argument.
LAZY_ARGUMENTS = {"IF": 1}
