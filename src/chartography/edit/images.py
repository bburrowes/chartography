"""Resizing album art and background images."""

from __future__ import annotations

from importlib.util import find_spec
from io import BytesIO
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Literal

from chartography.analysis.files import _ALBUM_NAMES, _ALBUM_SIZES, _BACKGROUND, BACKGROUND_SIZES
from chartography.edit.files import FileEdit
from chartography.errors import ChartError, MissingDependencyError

if TYPE_CHECKING:
    from PIL.Image import Image

Fit = Literal["crop", "pad", "stretch"]
"""What to do with an image of the wrong shape."""

_ALBUM: Final = (512, 512)


def resize_image(
    path: str | PathLike[str], size: tuple[int, int] | None = None, *, fit: Fit = "crop"
) -> FileEdit:
    """Plan resizing an image. The file keeps its name and format.

    Needs Pillow, which is in the ``viz`` extra.

    Args:
        path: Image file.
        size: Width and height in pixels. If left out, it depends on the name.
            Album art becomes 512x512, unless it is already 500x500. Backgrounds
            become the largest of 720p, 1080p and 1440p that needs no enlarging,
            or 720p if they are smaller than all of them.
        fit: ``crop`` fills the size and cuts off the edges that stick out,
            ``pad`` shows everything with black bars, and ``stretch`` distorts
            the image.

    Returns:
        The planned change. Call ``save`` on it to write it.

    Raises:
        ValueError: If ``size`` is left out and the name is not one that games
            use, or an argument is not valid.
        ChartError: If the image cannot be read or is animated.
        MissingDependencyError: If Pillow is not installed.

    Example:
        >>> edit = resize_image("My pack/Example/album.png")  # doctest: +SKIP
        >>> edit.changes  # doctest: +SKIP
        ('600x590 -> 512x512 (crop)',)
    """
    if find_spec("PIL") is None:
        raise MissingDependencyError(
            "resizing images needs Pillow. Install it with: pip install chartography[viz]"
        )
    from PIL import Image, ImageOps

    if fit not in ("crop", "pad", "stretch"):
        raise ValueError(f"fit must be crop, pad or stretch, got {fit!r}")
    if size is not None and min(size) <= 0:
        raise ValueError(f"size must be positive, got {size}")
    path = Path(path)
    is_album = path.name.lower() in _ALBUM_NAMES
    if size is None and not is_album and not _BACKGROUND.fullmatch(path.name):
        raise ValueError(f"size is needed for an image called {path.name!r}")

    before = path.read_bytes()
    try:
        with Image.open(BytesIO(before)) as image:
            old = image.size
            accepted = [size] if size else list(_ALBUM_SIZES if is_album else BACKGROUND_SIZES)
            if old in accepted:
                return FileEdit(path, before, before)
            if getattr(image, "is_animated", False):
                raise ChartError(f"animated images cannot be resized: {path}")
            if size is None:
                size = _ALBUM if is_album else _background_size(*old)
            kind, profile = image.format, image.info.get("icc_profile")
            # Cameras can store photos on their side, with a note to turn them.
            upright = _blendable(ImageOps.exif_transpose(image))
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ChartError(f"the image could not be read: {path}") from error

    method = Image.Resampling.LANCZOS
    if fit == "crop":
        result = ImageOps.fit(upright, size, method)
    elif fit == "pad":
        result = ImageOps.pad(upright, size, method)
    else:
        result = upright.resize(size, method)
    options: dict[str, Any] = {"icc_profile": profile} if profile else {}
    if kind in ("JPEG", "WEBP"):
        options["quality"] = 95
    output = BytesIO()
    result.save(output, kind, **options)
    note = f"{old[0]}x{old[1]} -> {size[0]}x{size[1]} ({fit})"
    return FileEdit(path, before, output.getvalue(), (note,))


def resize_images(folder: str | PathLike[str], *, fit: Fit = "crop") -> list[FileEdit]:
    """Plan resizing the album art and backgrounds in a song folder.

    Images that already have a size ``validate_folder`` accepts are left alone.

    Args:
        folder: Song folder.
        fit: What to do with images of the wrong shape, as in ``resize_image``.

    Returns:
        A planned change for each image that has the wrong size.

    Raises:
        ChartError: If an image cannot be read, or is animated and needs resizing.
        MissingDependencyError: If Pillow is not installed.

    Example:
        >>> for edit in resize_images("My pack/Example"):  # doctest: +SKIP
        ...     edit.save(backup="Backup")
    """
    names = sorted(item.name for item in Path(folder).iterdir() if item.is_file())
    found = [n for n in names if n.lower() in _ALBUM_NAMES or _BACKGROUND.fullmatch(n)]
    edits = [resize_image(Path(folder, name), fit=fit) for name in found]
    return [edit for edit in edits if edit.changed]


def _background_size(width: int, height: int) -> tuple[int, int]:
    fitting = [size for size in BACKGROUND_SIZES if size[0] <= width and size[1] <= height]
    return max(fitting, default=min(BACKGROUND_SIZES))


def _blendable(image: Image) -> Image:
    """Convert images with a palette, because their colours cannot be mixed."""
    if image.mode in ("P", "PA", "1"):
        has_alpha = image.mode == "PA" or "transparency" in image.info
        return image.convert("RGBA" if has_alpha else "RGB")
    image.load()
    return image
