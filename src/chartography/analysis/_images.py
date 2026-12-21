"""Reading the size of PNG and JPEG images from their headers."""

from __future__ import annotations

from pathlib import Path
from typing import BinaryIO, Final

_PNG: Final = b"\x89PNG\r\n\x1a\n"
# Markers that start a frame, which is where a JPEG stores its size.
_JPEG_FRAMES: Final = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}


def image_size(path: Path) -> tuple[int, int] | None:
    """Read the width and height of an image.

    What matters is the contents of the file, not its extension.

    Args:
        path: Image file.

    Returns:
        The size in pixels, or ``None`` if it is not a readable PNG or JPEG.
    """
    with path.open("rb") as file:
        start = file.read(24)
        if start.startswith(_PNG) and len(start) == 24 and start[12:16] == b"IHDR":
            size = int.from_bytes(start[16:20]), int.from_bytes(start[20:24])
        elif start.startswith(b"\xff\xd8"):
            file.seek(2)
            size = _jpeg_size(file)
        else:
            return None
    return size if all(size) else None


def _jpeg_size(file: BinaryIO) -> tuple[int, int]:
    """Skip from marker to marker until the one with the size."""
    while (byte := file.read(1)) == b"\xff":
        while byte == b"\xff":  # Any number of these can come before a marker.
            byte = file.read(1)
        length = int.from_bytes(file.read(2))
        if not byte or length < 2:
            break
        if byte[0] in _JPEG_FRAMES:
            frame = file.read(5)
            if len(frame) == 5:
                return int.from_bytes(frame[3:5]), int.from_bytes(frame[1:3])
            break
        file.seek(length - 2, 1)
    return 0, 0
