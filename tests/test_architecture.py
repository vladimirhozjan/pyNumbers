"""The layers: a module may import only from its own layer or from those below it."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1] / "src/pynumbers"
CORE = {"errors", "core"}


def imports(path: Path) -> set[str]:
    package = path.relative_to(ROOT).parts[:-1]
    found = set()
    tree = ast.parse(path.read_text("utf-8"))
    hidden = {
        n
        for b in ast.walk(tree)
        if isinstance(b, ast.If) and "TYPE_CHECKING" in ast.unparse(b.test)
        for n in ast.walk(b)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level and node not in hidden:
            base = package[: len(package) - node.level + 1]
            names = [node.module.split(".")] if node.module else [[a.name] for a in node.names]
            found |= {(*base, *name)[0] for name in names}
    return found


FILES = sorted(ROOT.rglob("*.py"))


@pytest.mark.parametrize("path", [p for p in FILES if p.parent.name == "core"], ids=lambda p: p.stem)
def test_core_knows_nothing_above_it(path):
    assert imports(path) <= CORE


@pytest.mark.parametrize("path", [p for p in FILES if p.parent.name == "formula"], ids=lambda p: p.stem)
def test_formula_stands_on_core_only(path):
    assert imports(path) <= CORE | {"formula", "coordinates"}


@pytest.mark.parametrize("path", [p for p in FILES if "calculation" in p.parts], ids=lambda p: p.stem)
def test_calculation_does_not_know_tables(path):
    allowed = {"calculation", "formula", "coordinates", "values", "formats", "display"}
    assert imports(path) <= CORE | allowed


@pytest.mark.parametrize(
    "name", ["display", "engine", "styles", "text", "formats", "graphics", "values", "comments", "media"]
)
def test_middle_layer_does_not_know_documents(name):
    assert not imports(ROOT / f"{name}.py") & {"document", "sheet", "objects", "tables", "charts", "drawing"}


def test_only_the_app_module_runs_programs():
    assert [p.name for p in FILES if "import subprocess" in p.read_text("utf-8")] == ["app.py"]
