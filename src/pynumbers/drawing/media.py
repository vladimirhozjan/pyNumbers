"""Pictures, movies, sounds, web videos, galleries, equations and 3D objects."""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from ..app import draw_model
from ..core.checks import one_of
from ..core.schema import new, stored
from ..media import image_size, media_duration
from ..styles import MEDIA_STYLE, Style, handled
from . import paths
from .base import Drawable, base_record
from .cutout import outline_without_colour
from .equations import equation_picture

if TYPE_CHECKING:
    from ..sheet import Sheet

Point = tuple[float, float]
FileLike = str | os.PathLike[str] | bytes


def load(source: FileLike, name: str) -> tuple[bytes, str]:
    """Return the content of a file and its name. ``name`` is for content without one."""
    if isinstance(source, bytes):
        return source, name
    path = Path(source)
    return path.read_bytes(), path.name


@dataclass(frozen=True, slots=True, kw_only=True)
class Adjustments:
    """Corrections of a picture, each from -1 to 1 with 0 for no change.

    ``bottom_level`` and ``top_level`` (0 to 1) become black and white. ``enhance`` lets the
    computer choose the light and the colours first.
    """

    exposure: float = 0.0
    saturation: float = 0.0
    contrast: float = 0.0
    highlights: float = 0.0
    shadows: float = 0.0
    sharpness: float = 0.0
    denoise: float = 0.0
    temperature: float = 0.0
    tint: float = 0.0
    bottom_level: float = 0.0
    top_level: float = 1.0
    gamma: float = 0.0
    enhance: bool = False

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if not -1 <= value <= 1:
                raise ValueError(f"{name} goes from -1 to 1, not {value}")
        if not 0 <= self.bottom_level < self.top_level:
            raise ValueError("bottom_level must be below top_level, and both from 0 to 1")


class Media(Drawable):
    """What all pictures, movies and sounds share: their look."""

    __slots__ = ()

    @property
    def style(self) -> Style:
        """Border, shadow, opacity and reflection."""
        return Style(**self._context.styles.values(self._record.style.id))

    def set_style(self, **parts: Any) -> None:
        values = dict(Style.of(parts).items())
        unknown = values.keys() - handled(MEDIA_STYLE)
        if unknown:
            raise ValueError(f"pictures and movies have no {', '.join(sorted(unknown))}")
        reference = self._edit().style
        reference.id = self._context.styles.variation(reference.id, values)


class Image(Media):
    """A picture.

    >>> photo = sheet.images.add("photo.jpg", at=(300, 0), size=(200, 150))
    >>> photo.crop(left=10, top=0, width=120, height=90)
    """

    __slots__ = ()

    @property
    def data(self) -> bytes | None:
        """The picture file. None if it is not in the document."""
        return self._store.data_bytes(self._record.file)

    @property
    def file_name(self) -> str:
        info = self._store.data_info(self._record.file)
        return info.short_name if info else ""

    @property
    def natural_size(self) -> Point:
        size = self._record.original_size
        return size.width, size.height

    def replace(self, picture: FileLike, *, name: str = "image.png") -> None:
        """Show another picture in the same place."""
        content, name = load(picture, name)
        old, adjustments = self._record.file.id, self.adjustments
        self.adjustments = Adjustments()
        record = self._edit()
        record.file.CopyFrom(self._store.add_data(content, name))
        width, height = image_size(content)
        record.original_size.width, record.original_size.height = width, height
        for field in (
            "small_file",
            "svg_file",
            "visible_outline",
            "cutout",
        ):
            record.ClearField(field)
        record.visible_outline.CopyFrom(_box_path(width, height))
        self._store.drop_data(old)
        self.adjustments = adjustments

    @property
    def cutout(self) -> str | None:
        """Outline of what stays of the picture after Instant Alpha, as SVG path text in its own pixels.

        None shows all of it.
        """
        record = self._record
        return paths.to_svg(record.cutout) if record.HasField("cutout") else None

    @cutout.setter
    def cutout(self, svg: str | None) -> None:
        record = self._edit()
        record.ClearField("cutout")
        if svg is not None:
            record.cutout.CopyFrom(paths.path_record(paths.parse_svg_path(svg)))

    def make_transparent(self, at: Point = (0, 0), *, tolerance: float = 0.1, everywhere: bool = False) -> None:
        """Take a colour out of the picture, like Instant Alpha: the one at a pixel, and what is like it.

        ``tolerance`` goes from 0 to 1. Only the area connected with the pixel goes, or
        with ``everywhere`` all places of that colour. This needs Pillow.
        """
        content = self.data
        if content is None:
            raise LookupError("the picture is not in the document")
        outline = outline_without_colour(content, at, tolerance, everywhere)
        self._edit().cutout.CopyFrom(paths.path_record(outline))

    @property
    def mask(self) -> tuple[float, float, float, float] | None:
        """The visible part as (left, top, width, height), or None for the whole picture."""
        reference = self._record.mask.id
        if reference not in self._store:
            return None
        box = self._store[reference].placement.frame
        return box.position.x, box.position.y, box.size.width, box.size.height

    def crop(
        self,
        left: float,
        top: float,
        width: float,
        height: float,
        *,
        shape: str = "rectangle",
    ) -> None:
        """Show only a part of the picture. Numbers count in points of its present size."""
        from .shapes import OUTLINES

        if shape not in OUTLINES:
            raise ValueError(f"no shape {shape!r}; use one of {', '.join(OUTLINES)}")
        mask = new("ImageMask", placement=base_record((left, top), (width, height)))
        for field in ("field_3", "title_hidden", "caption_hidden"):
            mask.placement.ClearField(field)
        mask.placement.parent.id = self._id
        mask.path.CopyFrom(OUTLINES[shape](width, height))
        old = self._record.mask.id
        self._edit().mask.CopyFrom(self._store.add(mask, near=self._id))
        if old:
            self._store.drop(old)

    def uncrop(self) -> None:
        old = self._record.mask.id
        if old:
            self._edit().ClearField("mask")
            self._store.drop(old)

    @property
    def adjustments(self) -> Adjustments:
        """Exposure, saturation and the other sliders of the Image panel.

        The library stores the values and does not draw the adjusted picture. The app shows it
        when somebody changes a slider there.
        """
        source = self._record.adjustments
        return Adjustments(**{f.name: _rounded(stored(source, f.name, f.default)) for f in fields(Adjustments)})

    @adjustments.setter
    def adjustments(self, value: Adjustments) -> None:
        record = self._edit()
        record.adjustments.Clear()
        if value == Adjustments():
            record.ClearField("adjustments")
            return
        for name, number in asdict(value).items():
            setattr(record.adjustments, name, number)


def _rounded(value: float | bool) -> float | bool:
    return value if isinstance(value, bool) else round(value, 4)


class Equation(Image):
    """An equation. The document holds its source and a picture of it."""

    __slots__ = ()

    @property
    def source(self) -> str:
        """LaTeX or MathML text."""
        record = self._record
        return record.equation


class WebVideo(Image):
    """A YouTube or Vimeo video, played from the web."""

    __slots__ = ()

    @property
    def url(self) -> str:
        return self._record.web_video.url


@dataclass(frozen=True, slots=True)
class GalleryPicture:
    data: bytes | None
    caption: str
    description: str


class Gallery(Image):
    """Several pictures in one place, to page through."""

    __slots__ = ()

    @property
    def pictures(self) -> list[GalleryPicture]:
        found = []
        for reference in self._record.gallery.pictures:
            item = self._store[reference]
            storage = item.caption.id
            caption = self._context.text.plain(storage) if storage in self._store else ""
            found.append(GalleryPicture(self._store.data_bytes(item.image), caption, item.description))
        return found


Loop = Literal["none", "repeat", "back_and_forth"]
_LOOPS: tuple[Loop, ...] = ("none", "repeat", "back_and_forth")


class Movie(Media):
    """A video file."""

    __slots__ = ()

    @property
    def data(self) -> bytes | None:
        return self._store.data_bytes(self._record.file)

    @property
    def file_name(self) -> str:
        info = self._store.data_info(self._record.file)
        return info.short_name if info else ""

    @property
    def volume(self) -> float:
        """From 0 to 1."""
        return round(self._record.volume, 4)

    @volume.setter
    def volume(self, value: float) -> None:
        self._edit().volume = min(max(value, 0.0), 1.0)

    @property
    def loop(self) -> Loop:
        return _LOOPS[self._record.loop]

    @loop.setter
    def loop(self, value: Loop) -> None:
        record = self._edit()
        record.loop = one_of(value, _LOOPS, "loop")

    @property
    def trim(self) -> tuple[float, float]:
        """Start and end of the part that plays, in seconds."""
        return round(self._record.trim_start, 4), round(self._record.trim_end, 4)

    @trim.setter
    def trim(self, value: tuple[float, float]) -> None:
        record = self._edit()
        record.trim_start, record.trim_end = value
        record.field_5 = max(record.field_5, value[0])


class Sound(Movie):
    """A sound file or recording."""

    __slots__ = ()


class Model3D(Movie):
    """A 3D object in USDZ format."""

    __slots__ = ()

    @property
    def data(self) -> bytes | None:
        return self._store.data_bytes(self._record.model.file)

    @property
    def turn(self) -> tuple[float, float, float]:
        """Yaw, pitch and roll in radians."""
        pose = self._record.model.turn
        return pose.angle_1, pose.angle_2, pose.angle_3


# -- making them -----------------------------------------------------------------------


def _box_path(width: float, height: float) -> Any:
    return paths.rectangle(width, height).path_shape.path


def _fit(natural: Point, size: Point | None, limit: float = 600.0) -> Point:
    if size is not None:
        return size
    scale = min(1.0, limit / max(natural)) if max(natural) else 1.0
    return natural[0] * scale, natural[1] * scale


def image_record(sheet: Sheet, content: bytes, name: str, at: Point, size: Point | None, style: str) -> Any:
    natural = image_size(content)
    width, height = _fit(natural, size)
    record = new(
        "Image",
        placement=base_record(at, (width, height)),
        style={"id": sheet._context.styles.by_identifier(style) or 0},
        size={"width": width, "height": height},
        original_size={"width": natural[0], "height": natural[1]},
        is_placeholder=0,
        field_18=0,
        visible_outline=_box_path(*natural),
    )
    record.file.CopyFrom(sheet._store.add_data(content, name))
    record.placement.parent.id = sheet._id
    record.placement.keep_proportions = True
    return record


def make_image(sheet: Sheet, picture: FileLike, name: str, at: Point, size: Point | None) -> int:
    record = image_record(sheet, *load(picture, name), at, size, "image-0-imageStyle")
    return sheet._store.add(record, near=sheet._id).id


def make_web_video(sheet: Sheet, url: str, poster: FileLike, at: Point, size: Point | None) -> int:
    content, name = load(poster, "poster.png")
    record = image_record(sheet, content, name, at, size, "movie-0-movieStyle")
    info = record.web_video
    info.url = url
    info.poster.CopyFrom(record.file)
    return sheet._store.add(record, near=sheet._id).id


def make_equation(sheet: Sheet, source: str, picture: FileLike | None, at: Point, size: Point | None) -> int:
    content, name = load(equation_picture(source) if picture is None else picture, "equation.pdf")
    record = image_record(sheet, content, name, at, size, "equation-0-imageStyle")
    record.equation = source
    record.equation_baseline = 0.0
    return sheet._store.add(record, near=sheet._id).id


def make_gallery(
    sheet: Sheet, pictures: Sequence[FileLike], captions: Sequence[str], at: Point, size: Point | None
) -> int:
    if not pictures:
        raise ValueError("a gallery needs pictures")
    if captions and len(captions) != len(pictures):
        raise ValueError("give one caption for each picture")
    store, styles = sheet._store, sheet._context.styles
    loaded = [load(p, f"image{i}.png") for i, p in enumerate(pictures, 1)]
    record = image_record(sheet, *loaded[0], at, size, "image-0-imageStyle")
    gallery = record.gallery
    gallery.field_2 = 1 if captions else 0
    look = styles.by_identifier("captions-0-paragraphstyle-Caption Text") or 0
    for number, (content, name) in enumerate(loaded):
        width, height = image_size(content)
        box = record.placement.frame.size
        item = new(
            "GalleryPicture", field_1={"width": 0.0, "height": 0.0}, scale=max(box.width / width, box.height / height)
        )
        item.image.CopyFrom(store.add_data(content, name))
        caption = captions[number] if captions else ""
        item.caption.id = sheet._context.text.create(caption, style=look, near=sheet._id)
        gallery.pictures.add().CopyFrom(store.add(item, near=sheet._id))
    gallery.caption.id = sheet._context.text.create("", style=look, near=sheet._id)
    return store.add(record, near=sheet._id).id


def make_movie(
    sheet: Sheet,
    file: FileLike,
    name: str,
    at: Point,
    size: Point,
    *,
    sound: bool,
    poster: FileLike | None = None,
    duration: float | None = None,
) -> int:
    content, name = load(file, name)
    length = duration if duration is not None else media_duration(content)
    record = new(
        "Movie",
        placement=base_record(at, size),
        trim_start=0.0,
        trim_end=length,
        field_5=0.0,
        volume=1.0,
        is_sound=sound,
        field_13=0,
        field_18=0,
        style={"id": sheet._context.styles.by_identifier("movie-0-movieStyle") or 0},
        size={"width": size[0], "height": size[1]},
        original_size={"width": size[0], "height": size[1]},
        loop=0,
        field_28=1,
    )
    record.file.CopyFrom(sheet._store.add_data(content, name))
    if poster is not None:
        record.poster.CopyFrom(sheet._store.add_data(*load(poster, "posterImage.png")))
    record.placement.parent.id = sheet._id
    record.placement.keep_proportions = True
    return sheet._store.add(record, near=sheet._id).id


def make_model(sheet: Sheet, file: FileLike, picture: FileLike | None, at: Point, size: Point | None) -> int:
    content, name = load(file, "model.usdz")
    thumbnail, _ = load(draw_model(content) if picture is None else picture, "model.png")
    width, height = _fit(image_size(thumbnail), size)
    identifier = make_movie(sheet, content, name, at, (width, height), sound=False, poster=thumbnail, duration=0.0)
    record = sheet._store.edit(identifier)
    info = record.model
    info.file.CopyFrom(record.file)
    record.ClearField("file")
    info.field_2 = info.field_6 = 0
    info.turn.angle_1 = info.turn.angle_2 = info.turn.angle_3 = 0.0
    info.frame.position.x = info.frame.position.y = 0.0
    info.frame.size.width, info.frame.size.height = width, height
    info.outline.CopyFrom(_box_path(width, height))
    return identifier
