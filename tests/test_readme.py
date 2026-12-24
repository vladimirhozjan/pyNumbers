"""The examples of the README run as written, one after another."""

import re
from pathlib import Path

import pynumbers as pn

README = Path(__file__).parents[1] / "README.md"


def test_examples(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    space: dict = {}
    for code in re.findall(r"```python\n(.*?)```", README.read_text("utf-8"), re.S):
        exec(code, space)
    assert [s.name for s in pn.Document("costs.numbers").sheets] == ["Sheet 1", "Sales", "Orders", "Form", "Drawing"]
