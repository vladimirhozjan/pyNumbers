"""Let the Numbers app itself calculate or export a document. Works on macOS only.

>>> from pynumbers import app
>>> app.export("costs.numbers", "costs.pdf")
>>> app.recalculate("costs.numbers")
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
from functools import cache
from pathlib import Path

from .errors import NumbersError, UnsupportedError

PathLike = str | os.PathLike[str]
_FORMATS = {
    ".pdf": "PDF",
    ".xlsx": "Microsoft Excel",
    ".csv": "CSV",
}
# Finds the document by its file, because the user may have others with the same name open.
_SCRIPT = """
on found(thePath)
  if application id "com.apple.Numbers" is not running then return missing value
  tell application id "com.apple.Numbers"
    repeat with one in documents
      try
        if POSIX path of (file of one as alias) is thePath then return contents of one
      end try
    end repeat
  end tell
  return missing value
end found

on run argv
  with timeout of {timeout} seconds
    set theDocument to found(item 1 of argv)
    if theDocument is not missing value then error "the document is already open in Numbers"
    set failure to missing value
    try
      -- On a locked screen the animation of a window never ends and blocks a thread of the app.
      -- After some 55 documents none would be left. The option holds only if this starts the app.
      do shell script "open -g -b com.apple.Numbers " & quoted form of (item 1 of argv) & ¬
        " --args -NSAutomaticWindowAnimationsEnabled NO"
      repeat {timeout} * 5 times
        set theDocument to found(item 1 of argv)
        if theDocument is not missing value then exit repeat
        delay 0.2
      end repeat
      if theDocument is missing value then error "Numbers did not open the document"
      tell application id "com.apple.Numbers"
        {action}
      end tell
    on error message
      set failure to message
    end try
  end timeout
  with timeout of 10 seconds
    -- A save under another name leaves both documents open.
    repeat with thePath in argv
      set theDocument to found(contents of thePath)
      if theDocument is not missing value then
        tell application id "com.apple.Numbers" to close theDocument saving no
      end if
    end repeat
    if failure is not missing value then error failure
  end timeout
end run
"""


def is_available() -> bool:
    """Tell if this computer has the Numbers app."""
    return location() is not None


@cache
def location() -> Path | None:
    """Return where the Numbers app is, or None if this computer does not have it."""
    if sys.platform != "darwin":
        return None
    found = subprocess.run(
        ["mdfind", "kMDItemCFBundleIdentifier == 'com.apple.Numbers'"], capture_output=True, text=True, check=False
    )
    places = [*found.stdout.splitlines(), *sorted(map(str, Path("/Applications").glob("Numbers*.app")))]
    return next((Path(place) for place in places if Path(place).exists()), None)


def shape_library() -> dict[str, list[str]]:
    """Return the names of the app's ready shapes by category, for ``sheet.shapes.add_from_library``."""
    from .drawing.library import library

    found: dict[str, list[str]] = {}
    for shape in library().values():
        for category in shape.categories:
            found.setdefault(category, []).append(shape.name)
    return found


def export(source: PathLike, target: PathLike, *, timeout: float = 60) -> Path:
    """Export a document. The ending of ``target`` says the format: .pdf, .xlsx or .csv.

    A CSV export of more than one table makes a folder with a file for each, as the app does.
    """
    target = Path(target).absolute()
    kind = _FORMATS.get(target.suffix.lower())
    if kind is None:
        raise ValueError(f"the app exports to {', '.join(_FORMATS)}, not {target.suffix!r}")
    _run(source, f"export theDocument to (POSIX file (item 2 of argv)) as {kind}", target, timeout)
    return target


def recalculate(source: PathLike, target: PathLike | None = None, *, timeout: float = 60) -> Path:
    """Have the app calculate all formulas and save, so that their values can be read.

    The result replaces ``source``, or goes to ``target``.
    """
    source = Path(source).resolve()
    target = Path(target).absolute() if target is not None else source
    # The app may write only beside documents that it can open.
    with tempfile.TemporaryDirectory(prefix=".pynumbers-", dir=target.parent) as folder:
        made = Path(folder) / "calculated.numbers"
        _run(source, "save theDocument in (POSIX file (item 2 of argv))", made, timeout)
        made.replace(target)
    return target


def draw_model(content: bytes) -> bytes:
    """Draw a 3D object (USDZ) as a PNG, with the tool that macOS has for it."""
    tool = shutil.which("usdrecord")
    if tool is None:
        raise UnsupportedError("only macOS can draw a 3D object; give a picture of it")
    with tempfile.TemporaryDirectory() as folder:
        file, drawn = Path(folder) / "model.usdz", Path(folder) / "model.png"
        file.write_bytes(content)
        with contextlib.suppress(subprocess.TimeoutExpired):
            subprocess.run([tool, "--imageWidth", "600", file, drawn], capture_output=True, timeout=60, check=False)
        if not drawn.exists():
            raise UnsupportedError("macOS cannot draw this 3D object; give a picture of it")
        return drawn.read_bytes()


def _run(source: PathLike, action: str, target: Path, timeout: float) -> None:
    if sys.platform != "darwin":
        raise NumbersError("only macOS has the Numbers app")
    source = Path(source).resolve()
    if not source.exists():
        raise FileNotFoundError(source)
    script = _SCRIPT.format(action=action, timeout=int(timeout))
    try:
        done = subprocess.run(
            ["osascript", "-", str(source), str(target)],
            input=script,
            capture_output=True,
            text=True,
            timeout=timeout + 15,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise NumbersError(f"Numbers did not finish in {timeout:g} seconds") from None
    if done.returncode:
        raise NumbersError(f"Numbers could not do it: {done.stderr.strip()}")
