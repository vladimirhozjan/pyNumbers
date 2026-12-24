"""pynumbers: read, write and create Apple Numbers documents.

>>> import pynumbers as pn
>>> doc = pn.Document()
>>> table = doc.sheets[0].tables.add("Costs", [["Item", "Price"], ["Paper", 12.5], ["Ink", 30]])
>>> table["B4"] = "=SUM(B2:B3)"
>>> doc.save("costs.numbers")
"""

from . import app, when
from .charts.axis import Axis
from .charts.chart import Chart
from .charts.series import Series
from .comments import Comment
from .document import Document
from .drawing.base import Drawable
from .drawing.group import Drawing, Group
from .drawing.media import Adjustments, Equation, Gallery, Image, Model3D, Movie, Sound, WebVideo
from .drawing.shapes import ConnectionLine, Line, Shape
from .errors import FormatError, FormulaError, NumbersError, PasswordError, UnsupportedError
from .formats import (
    Base,
    Checkbox,
    Currency,
    CustomDate,
    CustomNumber,
    CustomText,
    Date,
    Duration,
    Fraction,
    Number,
    Percentage,
    PopUp,
    Rating,
    Scientific,
    Slider,
    Stepper,
    Text,
)
from .forms import Form
from .graphics import Color, Gradient, ImageFill, Padding, Shadow, Stroke
from .sheet import Sheet
from .styles import Style, Tab
from .tables.cells import Cell, CellRange
from .tables.highlighting import Rule
from .tables.pivot import Pivot
from .tables.pivot_layout import PivotField, PivotValue
from .tables.table import Table
from .text import DropCap, RichText
from .values import CellError

__version__ = "0.1.0"

__all__ = [
    "Adjustments",
    "Axis",
    "Base",
    "Cell",
    "CellError",
    "CellRange",
    "Chart",
    "Checkbox",
    "Color",
    "Comment",
    "ConnectionLine",
    "Currency",
    "CustomDate",
    "CustomNumber",
    "CustomText",
    "Date",
    "Document",
    "Drawable",
    "Drawing",
    "DropCap",
    "Duration",
    "Equation",
    "Form",
    "FormatError",
    "FormulaError",
    "Fraction",
    "Gallery",
    "Gradient",
    "Group",
    "Image",
    "ImageFill",
    "Line",
    "Model3D",
    "Movie",
    "Number",
    "NumbersError",
    "Padding",
    "PasswordError",
    "Percentage",
    "Pivot",
    "PivotField",
    "PivotValue",
    "PopUp",
    "Rating",
    "RichText",
    "Rule",
    "Scientific",
    "Series",
    "Shadow",
    "Shape",
    "Sheet",
    "Slider",
    "Sound",
    "Stepper",
    "Stroke",
    "Style",
    "Tab",
    "Table",
    "Text",
    "UnsupportedError",
    "WebVideo",
    "app",
    "when",
]


def __dir__() -> list[str]:
    return __all__
