"""Reading charts from disk.

Every difference between file formats is handled in this subpackage, so the
rest of the library only ever sees a ``Song``.
"""

from __future__ import annotations

import os
from collections.abc import Collection, Iterable
from os import PathLike
from pathlib import Path

from chartography.errors import ChartParseError
from chartography.io.chart_reader import read_chart, read_chart_metadata
from chartography.io.ini import read_ini
from chartography.io.midi_reader import read_midi
from chartography.model import Metadata, Song, TrackKey

__all__ = [
    "choose_chart",
    "load",
    "load_metadata",
    "read_chart",
    "read_ini",
    "read_midi",
]


def choose_chart(names: Iterable[str]) -> str | None:
    """Pick the chart to load when a folder may hold several.

    Args:
        names: File names in the folder. Other kinds of file are ignored.

    Returns:
        The best chart, or ``None`` if there is none. A file named ``notes`` is
        best, then one marked as having forced notes. ``.mid`` is preferred
        over ``.chart``, as in Clone Hero.

    Example:
        >>> choose_chart(["original.mid", "notes.mid", "song.ini"])
        'notes.mid'
    """

    def preference(name: str) -> tuple[bool, bool, bool, str]:
        stem, suffix = os.path.splitext(name.lower())
        forced = stem.endswith(("[y]", "[f]", "(y)", "(f)"))
        return (stem != "notes", not forced, suffix != ".mid", stem)

    charts = [name for name in names if name.lower().endswith((".chart", ".mid"))]
    return min(charts, key=preference, default=None)


def _find(path: Path) -> tuple[Path, Metadata | None]:
    """Find the chart for a path, and read the ``song.ini`` beside it."""
    if path.is_dir():
        chosen = choose_chart(item.name for item in path.iterdir() if item.is_file())
        if chosen is None:
            raise FileNotFoundError(f"no .chart or .mid file in {path}")
        path = path / chosen
    if path.suffix.lower() not in (".chart", ".mid"):
        raise ValueError(f"not a .chart or .mid file: {path}")
    if not path.is_file():
        raise FileNotFoundError(f"no such file: {path}")
    ini = next((p for p in path.parent.iterdir() if p.name.lower() == "song.ini"), None)
    return path, read_ini(ini.read_bytes()) if ini else None


def load_metadata(path: str | PathLike[str]) -> Metadata:
    """Read only the title and settings of a song, which is much faster.

    Args:
        path: Song folder, ``.chart`` file or ``.mid`` file.

    Returns:
        The same metadata that ``load`` would give.

    Raises:
        FileNotFoundError: If the path does not exist or has no chart.
        ValueError: If the file is not a ``.chart`` or ``.mid`` file.
        ChartParseError: If the file is clearly not a chart.

    Example:
        >>> load_metadata("Songs/Example").artist  # doctest: +SKIP
        'Someone'
    """
    chart, metadata = _find(Path(path))
    with chart.open("rb") as file:
        beginning = file.read(16_384)
        if chart.suffix.lower() == ".mid":
            if not beginning.startswith(b"MThd"):
                raise ChartParseError("not a MIDI file")
            return metadata or Metadata()
        # The [Song] section nearly always comes first, so the rest can wait.
        section = beginning.find(b"[Song]")
        if section < 0 or beginning.find(b"}", section) < 0:
            beginning += file.read()
        else:
            beginning = beginning[: beginning.index(b"}", section) + 1]
    return read_chart_metadata(beginning, metadata)


def load(path: str | PathLike[str], *, tracks: Collection[TrackKey] | None = None) -> Song:
    """Load a song from a folder or a single chart file.

    For a folder, the chart named ``notes`` is preferred, and ``.mid`` is
    preferred over ``.chart``. A ``song.ini`` beside the chart is always read as
    well, and its values take priority.

    Args:
        path: Song folder, ``.chart`` file or ``.mid`` file.
        tracks: Only load these instrument tracks, which is faster for large
            charts. Loads all of them by default.

    Returns:
        The loaded song. Check ``diagnostics`` for problems that did not stop it
        from loading.

    Raises:
        FileNotFoundError: If the path does not exist or has no chart.
        ValueError: If the file is not a ``.chart`` or ``.mid`` file.
        ChartParseError: If the chart is too damaged to read.

    Example:
        >>> from chartography import Difficulty, Instrument, TrackKey
        >>> song = load("Songs/Example")  # doctest: +SKIP
        >>> expert = TrackKey(Instrument.GUITAR, Difficulty.EXPERT)
        >>> guitar_only = load("Songs/Example", tracks=[expert])  # doctest: +SKIP
    """
    chart, metadata = _find(Path(path))
    reader = read_chart if chart.suffix.lower() == ".chart" else read_midi
    return reader(chart.read_bytes(), metadata=metadata, tracks=tracks)
