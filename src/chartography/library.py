"""Working with folders that contain many songs.

``scan`` finds songs and reads their titles and settings, which is fast.
``measure`` also loads each chart and calculates something from it, ``check`` looks
for mistakes, and ``edit`` plans changes to charts before they are released.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
from collections import deque
from collections.abc import Callable, Collection, Iterable, Iterator
from concurrent.futures import Executor, Future, ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from functools import cmp_to_key, partial
from os import PathLike
from pathlib import Path
from typing import Any, Generic, TypeVar

from chartography.analysis.files import validate_folder
from chartography.edit.files import FileEdit
from chartography.errors import ChartError, Diagnostic
from chartography.io import choose_chart, load, load_metadata
from chartography.model import Metadata, Song, TrackKey

_DIGITS = re.compile(r"(\d+)")
_A = TypeVar("_A")
_T = TypeVar("_T")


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


@dataclass(frozen=True, slots=True)
class Measurement(Generic[_T]):
    """What ``measure`` calculated for one song.

    Attributes:
        entry: The song.
        value: What the function returned, or ``None`` if there was an error.
        error: What went wrong, or ``None``.

    Example:
        >>> entry = SongEntry(Path("Example/notes.chart"), Metadata(name="Example"))
        >>> Measurement(entry, value=13.0).value
        13.0
    """

    entry: SongEntry
    value: _T | None = None
    error: ChartError | None = None


def scan(root: str | PathLike[str], *, workers: int = 8) -> Iterator[SongEntry]:
    """Find every song below a folder.

    Only reads metadata, so it is much faster than loading each song. A song
    that cannot be read gives an entry with ``error`` set, and scanning goes on.

    Args:
        root: Folder to search.
        workers: Number of files to read at the same time.

    Returns:
        An iterator with one entry for each folder that holds a chart. If there
        are several charts in a folder, it gives the one ``load`` would choose.
        Folders come in the order Windows Explorer shows them (see
        ``folder_order``), each followed by the folders inside it.

    Raises:
        NotADirectoryError: If ``root`` is not a folder.
        ValueError: If ``workers`` is not positive.

    Example:
        >>> for entry in scan("D:/Songs"):  # doctest: +SKIP
        ...     if entry.metadata and entry.metadata.artist == "Metallica":
        ...         print(entry.metadata.name)
    """
    root = Path(root)
    if not root.is_dir():
        raise NotADirectoryError(f"not a folder: {root}")
    _check_workers(workers)
    return _run_in_order(ThreadPoolExecutor(workers), _read_entry, _find_charts(root), workers)


def measure(
    entries: Iterable[SongEntry],
    function: Callable[[Song], _T],
    *,
    tracks: Collection[TrackKey] | None = None,
    workers: int | None = None,
) -> Iterator[Measurement[_T]]:
    """Load many songs and calculate something for each.

    Songs are spread over several processes, which has two consequences. The
    function must be defined with ``def`` at the top level of a file, and a
    script that calls ``measure`` must do so under ``if __name__ == "__main__":``.

    A song that cannot be loaded or calculated gives a result with ``error``
    set, and measuring goes on.

    Args:
        entries: Songs to measure, usually from ``scan``.
        function: Takes a loaded song and returns a result. What it returns is
            sent between processes, so return numbers and not whole songs.
        tracks: Only load these instrument tracks, which is faster.
        workers: Number of processes. Uses up to four by default.

    Returns:
        An iterator with one result for each entry, in the same order.

    Raises:
        ValueError: If ``workers`` is not positive.

    Example:
        >>> def peak(song):
        ...     return max(summarize(t, song.tempo_map).peak_nps for t in song.tracks.values())
        >>> results = measure(scan("D:/Songs"), peak)  # doctest: +SKIP
        >>> fastest = max(results, key=lambda result: result.value or 0)  # doctest: +SKIP
    """
    if workers is None:
        workers = min(os.cpu_count() or 1, 4)
    _check_workers(workers)
    # Sets cannot always be told apart from other collections once copied.
    calculate = partial(_measure_entry, function, None if tracks is None else tuple(tracks))
    return _run_in_order(ProcessPoolExecutor(workers), calculate, entries, workers)


def check(
    entries: Iterable[SongEntry], *, workers: int | None = None
) -> Iterator[Measurement[list[Diagnostic]]]:
    """Check many song folders for mistakes.

    Like ``measure``, this uses several processes, so a script must call it under
    ``if __name__ == "__main__":``.

    Args:
        entries: Songs to check, usually from ``scan``.
        workers: Number of processes. Uses up to four by default.

    Returns:
        An iterator with one result for each entry, in the same order. The value
        is what ``chartography.analysis.files.validate_folder`` finds.

    Raises:
        ValueError: If ``workers`` is not positive.

    Example:
        >>> for result in check(scan("D:/Songs")):  # doctest: +SKIP
        ...     for problem in result.value or []:
        ...         if problem.code == "background-size":
        ...             print(result.entry.path.parent, problem.message)
    """
    if workers is None:
        workers = min(os.cpu_count() or 1, 4)
    _check_workers(workers)
    return _run_in_order(ProcessPoolExecutor(workers), _check_entry, entries, workers)


def _check_entry(entry: SongEntry) -> Measurement[list[Diagnostic]]:
    try:
        return Measurement(entry, validate_folder(entry.path.parent))
    except Exception as error:  # One bad song must not stop the others.
        return Measurement(entry, error=_as_chart_error(error))


def edit(
    entries: Iterable[SongEntry],
    function: Callable[[Path], FileEdit | Iterable[FileEdit] | None],
    *,
    workers: int | None = None,
) -> Iterator[Measurement[list[FileEdit]]]:
    """Plan changes to every song in a pack. Nothing is written until it is saved.

    Meant for charters preparing a release. See ``chartography.edit`` for why
    released charts should not be edited.

    Like ``measure``, this uses several processes, so the function must be
    defined at the top level of a file, and a script must call this under
    ``if __name__ == "__main__":``.

    A song that cannot be edited gives a result with ``error`` set, and editing
    goes on.

    Args:
        entries: Songs to edit, usually from ``scan``.
        function: Takes a song folder and returns what to change. This can be
            one of the functions in ``chartography.edit``, such as
            ``mark_explicit`` or ``resize_images``, or your own. It can only
            change each file once, so use one call to ``edit_ini`` with all the
            values, or save one set of changes before planning the next.
        workers: Number of processes. Uses up to four by default.

    Returns:
        An iterator with one result for each entry, in the same order. The value
        lists the files that would change, and is empty if there are none.

    Raises:
        ValueError: If ``workers`` is not positive.

    Example:
        >>> from chartography.edit import mark_explicit
        >>> for result in edit(scan("My pack"), mark_explicit):  # doctest: +SKIP
        ...     if result.error:
        ...         print(result.entry.path, result.error)
        ...     for change in result.value or []:
        ...         print(change)
        ...         change.save(backup="Backup")
    """
    if workers is None:
        workers = min(os.cpu_count() or 1, 4)
    _check_workers(workers)
    plan = partial(_edit_entry, function)
    return _run_in_order(ProcessPoolExecutor(workers), plan, entries, workers)


def _edit_entry(
    function: Callable[[Path], FileEdit | Iterable[FileEdit] | None], entry: SongEntry
) -> Measurement[list[FileEdit]]:
    try:
        planned = function(entry.path.parent)
        edits = [planned] if isinstance(planned, FileEdit) else list(planned or ())
        edits = [item for item in edits if item.changed]
        if len({item.path for item in edits}) < len(edits):
            raise ChartError("the function changes the same file more than once")
        return Measurement(entry, edits)
    except Exception as error:  # One bad song must not stop the others.
        return Measurement(entry, error=_as_chart_error(error))


def _check_workers(workers: int) -> None:
    if workers <= 0:
        raise ValueError(f"workers must be positive, got {workers}")


def _natural_key(name: str) -> tuple[tuple[tuple[int, int | str], ...], str]:
    """Sort as people read: case is ignored, and numbers go by their value.

    Names that differ only in case or leading zeros still get a fixed order, by
    the name itself, but only after everything else is equal.
    """
    parts = tuple(
        (0, int(part)) if part.isdigit() else (1, part.casefold())
        for part in _DIGITS.split(name)
        if part
    )
    return parts, name


def _explorer_key() -> Callable[[str], Any]:
    """Windows Explorer's order on Windows, and a close match elsewhere."""
    if sys.platform == "win32":
        try:
            compare = ctypes.windll.shlwapi.StrCmpLogicalW
        except (AttributeError, OSError):
            return _natural_key
        compare.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p)
        compare.restype = ctypes.c_int
        return cmp_to_key(lambda a, b: compare(a, b) or (a > b) - (a < b))
    return _natural_key


def folder_order(names: Iterable[str]) -> list[str]:
    """Sort folder names in the order Windows Explorer shows them.

    Case is ignored and numbers go by their value, so "song 9" comes before
    "Song 10". ``scan`` finds songs in this order.

    Args:
        names: Folder or file names.

    Returns:
        The names, sorted.

    Example:
        >>> folder_order(["b", "Song 10", "apple", "Song 9", "Zebra"])
        ['apple', 'b', 'Song 9', 'Song 10', 'Zebra']
    """
    return sorted(names, key=_explorer_key())


def _find_charts(root: Path) -> Iterator[Path]:
    """Yield the chart to load from each folder, in Explorer's order."""
    key = _explorer_key()
    for folder, folders, names in os.walk(root):
        folders.sort(key=key)
        if chosen := choose_chart(names):
            yield Path(folder, chosen)


def _read_entry(path: Path) -> SongEntry:
    try:
        return SongEntry(path, load_metadata(path))
    except (ChartError, OSError) as error:
        return SongEntry(path, error=_as_chart_error(error))


def _measure_entry(
    function: Callable[[Song], _T], tracks: Collection[TrackKey] | None, entry: SongEntry
) -> Measurement[_T]:
    if entry.error is not None:
        return Measurement(entry, error=entry.error)
    try:
        return Measurement(entry, function(entry.load(tracks=tracks)))
    except Exception as error:  # One bad song must not stop the others.
        return Measurement(entry, error=_as_chart_error(error))


def _as_chart_error(error: Exception) -> ChartError:
    """Make an error that says what happened and can be sent between processes."""
    if isinstance(error, ChartError):
        return error
    return ChartError(f"{type(error).__name__}: {error}")


def _run_in_order(
    pool: Executor, function: Callable[[_A], _T], items: Iterable[_A], workers: int
) -> Iterator[_T]:
    """Run a function in a pool, keeping only a few results waiting at a time."""
    waiting: deque[Future[_T]] = deque()
    try:
        for item in items:
            waiting.append(pool.submit(function, item))
            if len(waiting) >= workers * 4:
                yield waiting.popleft().result()
        while waiting:
            yield waiting.popleft().result()
    finally:
        # Reached early if the caller stops before the end.
        pool.shutdown(cancel_futures=True)
