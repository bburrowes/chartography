"""Marking songs that have explicit lyrics."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from os import PathLike
from typing import Final

from chartography.analysis.lyrics import words
from chartography.analysis.profanity import find_profanity
from chartography.edit.files import FileEdit
from chartography.edit.ini import edit_ini
from chartography.io import load, load_metadata

_KEY: Final = "explicit_lyrics"


def mark_explicit(
    folder: str | PathLike[str],
    *,
    extra: Iterable[str] = (),
    mark_clean: bool = False,
    overwrite: bool = False,
    create: bool = False,
) -> FileEdit | None:
    """Plan setting ``explicit_lyrics`` from the lyrics of a song.

    Songs with strong profanity or slurs in their charted lyrics get
    ``explicit_lyrics = True``. Both ``.chart`` and ``.mid`` charts work. Songs
    without charted lyrics are never marked, so check those by hand.

    Args:
        folder: Song folder.
        extra: More words that count, as in
            ``chartography.analysis.profanity.find_profanity``.
        mark_clean: Also write ``explicit_lyrics = False`` for songs that have
            lyrics without any of those words.
        overwrite: Replace a value that is already there. By default, songs that
            have one are left alone.
        create: Make a ``song.ini`` if there is none, as in ``edit_ini``.

    Returns:
        The planned change, or ``None`` if there is nothing to change. Its
        ``changes`` include the words that were found.

    Raises:
        FileNotFoundError: If there is no chart, or no ``song.ini`` and
            ``create`` is ``False``.
        ChartError: If the chart or ``song.ini`` is too damaged, or the list of
            slurs included in this package is damaged.

    Example:
        >>> edit = mark_explicit("My pack/Example")  # doctest: +SKIP
        >>> if edit:  # doctest: +SKIP
        ...     edit.save()
    """
    if _KEY in load_metadata(folder).raw and not overwrite:
        return None
    song = load(folder, tracks=())
    found = find_profanity(song, extra=extra)
    if not found and not (mark_clean and words(song)):
        return None
    edit = edit_ini(folder, {_KEY: bool(found)}, create=create)
    if not edit.changed:
        return None
    unique = ", ".join(dict.fromkeys(word.text.lower() for word in found))
    return replace(edit, changes=(*edit.changes, f"found: {unique or 'nothing'}"))
