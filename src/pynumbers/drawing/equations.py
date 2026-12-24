"""Pictures of equations, which the app wants beside their source."""

from __future__ import annotations

from io import BytesIO

from ..errors import UnsupportedError


def equation_picture(source: str) -> bytes:
    """Draw a LaTeX equation as a PDF, in black."""
    if source.lstrip().startswith("<"):
        raise UnsupportedError("an equation in MathML needs a picture of it")
    try:
        from matplotlib import mathtext
        from matplotlib.font_manager import FontProperties
    except ImportError:
        raise UnsupportedError(
            "drawing an equation needs matplotlib: pip install pynumbers[equations]; or give a picture of it"
        ) from None
    made = BytesIO()
    try:
        mathtext.math_to_image(f"${source}$", made, format="pdf", prop=FontProperties(size=18, math_fontfamily="stix"))
    except ValueError as error:
        raise UnsupportedError(f"cannot draw this equation, so it needs a picture of it: {error}") from None
    return made.getvalue()
