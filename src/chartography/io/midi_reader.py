"""Reader for MIDI (``.mid``) charts."""

from __future__ import annotations

from collections.abc import Collection

from chartography.model import Metadata, Song, TrackKey


def read_midi(
    data: bytes,
    *,
    metadata: Metadata | None = None,
    tracks: Collection[TrackKey] | None = None,
) -> Song:
    """Read the contents of a ``.mid`` file.

    Solo and star power markers in MIDI cover every difficulty of an
    instrument, so they are copied to each of its tracks. Most callers should
    use ``chartography.load``, which also finds and reads ``song.ini``.

    Args:
        data: Complete contents of the file.
        metadata: Metadata from ``song.ini``. It can change how notes are read,
            for example through ``multiplier_note``.
        tracks: Only read these tracks. Reads all of them by default.

    Returns:
        The loaded song.

    Raises:
        ChartParseError: If the MIDI structure is damaged or unsupported.

    Example:
        >>> from pathlib import Path
        >>> song = read_midi(Path("notes.mid").read_bytes())  # doctest: +SKIP
    """
    raise NotImplementedError
