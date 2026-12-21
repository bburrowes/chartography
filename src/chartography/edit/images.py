"""Resizing and replacing album art and background images."""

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

ImageKind = Literal["album", "background"]
"""Which image of a song to replace."""

_ALBUM: Final = (512, 512)
_FORMATS: Final = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".bmp": "BMP",
    ".gif": "GIF",
    ".webp": "WEBP",
}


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
    _require_pillow()
    _check_options(size, fit)
    path = Path(path)
    is_album = path.name.lower() in _ALBUM_NAMES
    if size is None and not is_album and not _BACKGROUND.fullmatch(path.name):
        raise ValueError(f"size is needed for an image called {path.name!r}")

    before = path.read_bytes()
    old = _size(before, path)
    accepted = [size] if size else list(_ALBUM_SIZES if is_album else BACKGROUND_SIZES)
    if old in accepted:  # Even if it is animated, it can stay as it is.
        return FileEdit(path, before, before)
    image, kind, profile = _open(before, path)
    if size is None:
        size = _ALBUM if is_album else _background_size(*old)
    after = _encode(_fitted(image, size, fit), kind, profile)
    note = f"{old[0]}x{old[1]} -> {size[0]}x{size[1]} ({fit})"
    return FileEdit(path, before, after, (note,))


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


def replace_image(
    folder: str | PathLike[str],
    source: str | PathLike[str],
    kind: ImageKind,
    *,
    size: tuple[int, int] | None = None,
    fit: Fit = "crop",
) -> list[FileEdit]:
    """Plan putting a new album art or background image in a song folder.

    An image that is already there keeps its name and format, so the folder does
    not end up with two. If there are several album art files, all of them are
    replaced, so the game shows the new picture whichever it picks. Numbered
    backgrounds, such as ``background2.jpg``, are left alone. If there is no
    image yet, a new one is made: ``album.jpg`` or ``background.jpg`` for a JPEG
    source, and ``.png`` otherwise.

    Needs Pillow, which is in the ``viz`` extra.

    Args:
        folder: Song folder.
        source: The new picture. Any size works.
        kind: ``album`` or ``background``.
        size: Width and height in pixels. If left out, album art becomes
            512x512, and a background becomes the largest of 720p, 1080p and
            1440p that needs no enlarging of the source, or 720p.
        fit: What to do with a source of the wrong shape, as in ``resize_image``.

    Returns:
        A planned change for each file that would change. A file that would
        become exactly what it is already is left out.

    Raises:
        NotADirectoryError: If ``folder`` is not a folder.
        ValueError: If an argument is not valid.
        ChartError: If the source cannot be read, is animated, or cannot be
            written in a format of a file it replaces.
        MissingDependencyError: If Pillow is not installed.

    Example:
        >>> for edit in replace_image("My pack/Example", "art.jpg", "album"):  # doctest: +SKIP
        ...     edit.save(backup="Backup")
    """
    _require_pillow()
    _check_options(size, fit)
    if kind not in ("album", "background"):
        raise ValueError(f"kind must be album or background, got {kind!r}")
    folder, source = Path(folder), Path(source)
    if not folder.is_dir():
        raise NotADirectoryError(f"not a folder: {folder}")

    image, source_kind, profile = _open(source.read_bytes(), source)
    if size is None:
        size = _ALBUM if kind == "album" else _background_size(*image.size)
    names = sorted(item.name for item in folder.iterdir() if item.is_file())
    if kind == "album":
        targets = [name for name in names if name.lower() in _ALBUM_NAMES]
    else:
        targets = [name for name in names if _BACKGROUND.fullmatch(name) and name[10] == "."]
    if not targets:
        targets = [f"{kind}.jpg" if source_kind == "JPEG" else f"{kind}.png"]

    fitted = _fitted(image, size, fit)
    note = f"replaced with {source.name} ({size[0]}x{size[1]}, {fit})"
    edits = []
    for name in targets:
        path = folder / name
        before = path.read_bytes() if path.exists() else None
        after = _encode(fitted, _FORMATS[path.suffix.lower()], profile)
        edits.append(FileEdit(path, before, after, ("created" if before is None else note,)))
    return [edit for edit in edits if edit.changed]


def _require_pillow() -> None:
    if find_spec("PIL") is None:
        raise MissingDependencyError(
            "changing images needs Pillow. Install it with: pip install chartography[viz]"
        )


def _check_options(size: tuple[int, int] | None, fit: str) -> None:
    if fit not in ("crop", "pad", "stretch"):
        raise ValueError(f"fit must be crop, pad or stretch, got {fit!r}")
    if size is not None and min(size) <= 0:
        raise ValueError(f"size must be positive, got {size}")


def _size(data: bytes, path: Path) -> tuple[int, int]:
    """Read the size of an image as stored, before any turning."""
    from PIL import Image

    try:
        with Image.open(BytesIO(data)) as image:
            return image.size
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ChartError(f"the image could not be read: {path}") from error


def _open(data: bytes, path: Path) -> tuple[Image, str, bytes | None]:
    """Read an image the right way up, with its format and colour profile."""
    from PIL import Image, ImageOps

    try:
        with Image.open(BytesIO(data)) as image:
            if getattr(image, "is_animated", False):
                raise ChartError(f"animated images cannot be changed: {path}")
            kind, profile = image.format or "PNG", image.info.get("icc_profile")
            # Cameras can store photos on their side, with a note to turn them.
            return _blendable(ImageOps.exif_transpose(image)), kind, profile
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ChartError(f"the image could not be read: {path}") from error


def _fitted(image: Image, size: tuple[int, int], fit: Fit) -> Image:
    from PIL import Image, ImageOps

    method = Image.Resampling.LANCZOS
    if fit == "crop":
        return ImageOps.fit(image, size, method)
    if fit == "pad":
        return ImageOps.pad(image, size, method)
    return image.resize(size, method)


def _encode(image: Image, kind: str, profile: bytes | None) -> bytes:
    options: dict[str, Any] = {"icc_profile": profile} if profile else {}
    if kind in ("JPEG", "WEBP"):
        options["quality"] = 95
    if kind in ("JPEG", "BMP") and image.mode not in ("RGB", "L"):
        image = image.convert("RGB")  # These cannot store transparency.
    output = BytesIO()
    try:
        image.save(output, kind, **options)
    except (OSError, ValueError) as error:
        raise ChartError(f"the image could not be written as {kind}") from error
    return output.getvalue()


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
