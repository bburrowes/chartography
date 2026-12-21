"""Working with folders that contain many songs."""

from __future__ import annotations

from collections.abc import Collection, Iterator
from dataclasses import dataclass
from os import PathLike
from pathlib import Path

from chartography.errors import ChartError
from chartography.io import load
from chartography.model import Metadata, Song, TrackKey


@dataclass(frozen=True, slots=True)
class SongEntry:
    """A song found by ``scan``. Its notes are not loaded yet.

    Attributes:
        path: Chart file.
        metadata: Song information, or ``None`` if it could not be read.
        error: What went wrong, or ``None``.

    Example:
        >>> entry = SongEntry(Path("Example/notes.chart"), Metadata(name="Example"))
        >>> entry.error is None
        True
    """

    path: Path
    metadata: Metadata | None = None
    error: ChartError | None = None

    def load(self, *, tracks: Collection[TrackKey] | None = None) -> Song:
        """Load the whole song.

        Args:
            tracks: Only load these instrument tracks.

        Returns:
            The loaded song.

        Raises:
            ChartParseError: If the chart is too damaged to read.

        Example:
            >>> entry.load().sections[0].name  # doctest: +SKIP
            'Intro'
        """
        return load(self.path, tracks=tracks)


def scan(root: str | PathLike[str], *, workers: int | None = None) -> Iterator[SongEntry]:
    """Find every song below a folder.

    Only reads metadata, so it is much faster than loading each song. A song
    that cannot be read gives an entry with ``error`` set, and scanning goes on.

    Args:
        root: Folder to search.
        workers: Number of processes to use. Chosen automatically by default.

    Yields:
        An entry for each chart file, in no particular order.

    Raises:
        NotADirectoryError: If ``root`` is not a folder.

    Example:
        >>> for entry in scan("D:/Songs"):  # doctest: +SKIP
        ...     if entry.metadata and entry.metadata.artist == "Metallica":
        ...         print(entry.metadata.name)
    """
    raise NotImplementedError
