"""Changing the values in ``song.ini``."""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from os import PathLike
from pathlib import Path
from typing import Final

from chartography.edit._text import TextFile, check_single_line, read_text, split_ending
from chartography.edit.files import FileEdit
from chartography.errors import ChartError
from chartography.io import load_metadata

_LINE: Final = re.compile(r"(\s*([A-Za-z][\w ./-]*?)\s*=\s*)(.*?)(\s*)")
_KEY: Final = re.compile(r"[A-Za-z][\w./-]*")
_SECTION: Final = re.compile(r"\s*\[\s*(.+?)\s*\]\s*")
# Games read these the same way, so there is no need to rewrite one as another.
_SAME: Final = {"1": "true", "0": "false"}


def edit_ini(
    path: str | PathLike[str],
    changes: Mapping[str, str | int | float | None],
    *,
    create: bool = False,
    add_header: bool = False,
    remove_lines: Collection[str] = (),
    join_lines: Collection[str] = (),
) -> FileEdit:
    """Plan changes to the values in a ``song.ini`` file.

    Keys can be anything, including ones that chartography does not know. A new
    key goes at the end of the ``[song]`` section. All other lines stay exactly
    as they are.

    Args:
        path: Song folder or ``.ini`` file.
        changes: New value for each key. Use ``True`` and ``False`` for settings
            that are on or off, and ``None`` to remove a key. Upper and lower
            case are the same in keys.
        create: Make a ``song.ini`` if there is none. It starts with the name,
            artist, album, genre, year, charter, length, preview start and
            delay from the chart, then gets the changes. A ``.mid`` chart has
            none of these, so only the changes go in. The new file is UTF-8.
        add_header: Add a ``[song]`` line at the top if the file has none,
            instead of raising.
        remove_lines: Lines to remove, wherever they are, as their text without
            spaces at either end. For lines that cannot be read as a value.
        join_lines: Lines to add to the end of the line before them, with a
            space between, given in the same way. For values split over lines.

    Returns:
        The planned change. Call ``save`` on it to write it. Its ``creates`` is
        ``True`` if it makes a new file.

    Raises:
        FileNotFoundError: If there is no ``song.ini`` and ``create`` is
            ``False``, or there is no chart to create one from.
        ChartError: If the file has no ``[song]`` section, or cannot be edited
            without damaging it.
        ValueError: If a key or value could not be read back.

    Example:
        Give every song in a pack the same icon:

        >>> from functools import partial
        >>> from chartography.library import edit, scan
        >>> set_icon = partial(edit_ini, changes={"icon": "mypack"})
        >>> for result in edit(scan("My pack"), set_icon):  # doctest: +SKIP
        ...     for change in result.value or []:
        ...         change.save()

        Make the file for a song that has none:

        >>> edit_ini("My pack/Example", {"icon": "mypack"}, create=True).creates  # doctest: +SKIP
        True
    """
    wanted: dict[str, str | None] = {}
    for key, value in changes.items():
        if not _KEY.fullmatch(key):
            raise ValueError(f"not a usable key: {key!r}")
        wanted[key.lower()] = None if value is None else str(value).strip()
        check_single_line(wanted[key.lower()] or "", key)
    path = _find_ini(Path(path), create)
    before: bytes | None
    notes = []
    if path.exists():
        before = path.read_bytes()
        text = read_text(before)
    elif create:
        before = None
        text = read_text(_new_ini(path.parent))
        notes.append("song.ini: created from the chart")
    else:
        raise FileNotFoundError(f"no such file: {path}")
    _fix_lines(text, remove_lines, join_lines, notes)
    if add_header and not any(_is_song_header(line) for line in text.lines):
        text.lines.insert(0, f"[song]{text.newline}")
        notes.append("[song]: added at the top")
    start, end = _song_section(text.lines, path)

    seen = set()
    section = []
    for line in text.lines[start:end]:
        content, ending = split_ending(line)
        match = _LINE.fullmatch(content)
        key = match[2].lower() if match else ""
        if match is None or key not in wanted:
            section.append(line)
            continue
        seen.add(key)
        old, new = match[3], wanted[key]
        if new is None:
            notes.append(f"{key}: removed (was {old!r})")
        elif new == old or _SAME.get(old, old).lower() == new.lower() in ("true", "false"):
            section.append(line)
        else:
            space = " " if match[1].endswith("=") else ""
            section.append(f"{match[1]}{space}{new}{match[4]}{ending}")
            notes.append(f"{key}: {old!r} -> {new!r}")

    position = len(section)
    while position and not section[position - 1].strip():
        position -= 1
    for key, new in wanted.items():
        if new is not None and key not in seen:
            section.insert(position, f"{key} = {new}{text.newline}")
            position += 1
            notes.append(f"{key}: added as {new!r}")
    if not notes and before is not None:
        return FileEdit(path, before, before)
    text.lines[start:end] = section
    return FileEdit(path, before, text.encode(), tuple(notes))


def _is_song_header(line: str) -> bool:
    header = _SECTION.fullmatch(split_ending(line)[0])
    return header is not None and header[1].lower() == "song"


def _fix_lines(
    text: TextFile, remove: Collection[str], join: Collection[str], notes: list[str]
) -> None:
    """Remove lines, or join them to the line before, matched by their text."""
    if not remove and not join:
        return
    lines: list[str] = []
    for line in text.lines:
        content, ending = split_ending(line)
        bare = content.strip()
        if bare and bare in remove:
            notes.append(f"removed the line {bare!r}")
        elif bare and bare in join and lines:
            before, before_ending = split_ending(lines[-1])
            lines[-1] = f"{before.rstrip()} {bare}{before_ending or ending}"
            notes.append(f"joined {bare!r} to the line before")
        else:
            lines.append(line)
    text.lines = lines


def _find_ini(path: Path, create: bool) -> Path:
    if path.is_dir():
        found = next((item for item in path.iterdir() if item.name.lower() == "song.ini"), None)
        if found is None:
            if create:
                return path / "song.ini"
            raise FileNotFoundError(f"no song.ini in {path}")
        return found
    if path.suffix.lower() != ".ini":
        raise ValueError(f"not a song folder or .ini file: {path}")
    return path


def _new_ini(folder: Path) -> bytes:
    """Start a ``song.ini`` with what the chart says about the song."""
    metadata = load_metadata(folder)
    values: dict[str, object] = {
        "name": metadata.name,
        "artist": metadata.artist,
        "album": metadata.album,
        "genre": metadata.genre,
        "year": metadata.year,
        "charter": metadata.charter,
        "song_length": metadata.length_ms,
        "preview_start_time": metadata.preview_start_ms,
        "delay": metadata.delay_ms or None,
    }
    lines = ["[song]"]
    for key, value in values.items():
        text = "" if value is None else str(value).strip()
        if text and len(text.splitlines()) == 1:
            lines.append(f"{key} = {text}")
    return "".join(line + "\r\n" for line in lines).encode()


def _song_section(lines: list[str], path: Path) -> tuple[int, int]:
    """Find the first line after the ``[song]`` header, and the end of the section."""
    start = None
    for index, line in enumerate(lines):
        header = _SECTION.fullmatch(line)
        if header and start is not None:
            return start, index
        if header and header[1].lower() == "song":
            start = index + 1
    if start is None:
        raise ChartError(f"there is no [song] section in {path}")
    return start, len(lines)
