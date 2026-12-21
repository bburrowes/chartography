"""Reading charts from disk.

Every difference between file formats is handled in this subpackage, so the
rest of the library only ever sees a ``Song``.
"""

from __future__ import annotations

from collections.abc import Collection
from os import PathLike
from pathlib import Path

from chartography.io.chart_reader import read_chart
from chartography.io.ini import read_ini
from chartography.io.midi_reader import read_midi
from chartography.model import Song, TrackKey

__all__ = ["load", "read_chart", "read_ini", "read_midi"]


def _choose_chart(folder: Path) -> Path:
    """Pick the chart to load when a folder may hold several."""

    def preference(path: Path) -> tuple[bool, bool, bool, str]:
        stem = path.stem.lower()
        forced = stem.endswith(("[y]", "[f]", "(y)", "(f)"))
        return (stem != "notes", not forced, path.suffix.lower() != ".chart", stem)

    charts = [p for p in folder.iterdir() if p.suffix.lower() in (".chart", ".mid") and p.is_file()]
    if not charts:
        raise FileNotFoundError(f"no .chart or .mid file in {folder}")
    return min(charts, key=preference)


def load(path: str | PathLike[str], *, tracks: Collection[TrackKey] | None = None) -> Song:
    """Load a song from a folder or a single chart file.

    For a folder, the chart named ``notes`` is preferred, and ``.chart`` is
    preferred over ``.mid``. A ``song.ini`` beside the chart is always read as
    well, and its values take priority. Reading ``.mid`` is not written yet.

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
    path = Path(path)
    if path.is_dir():
        path = _choose_chart(path)
    readers = {".chart": read_chart, ".mid": read_midi}
    reader = readers.get(path.suffix.lower())
    if reader is None:
        raise ValueError(f"not a .chart or .mid file: {path}")
    data = path.read_bytes()
    ini = next((p for p in path.parent.iterdir() if p.name.lower() == "song.ini"), None)
    metadata = read_ini(ini.read_bytes()) if ini else None
    return reader(data, metadata=metadata, tracks=tracks)
