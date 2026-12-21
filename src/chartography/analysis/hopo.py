"""Working out how each fretted note is played."""

from __future__ import annotations

from chartography.model import FretNote, NoteKind, TempoMap, Track


def resolve(
    track: Track[FretNote], tempo_map: TempoMap, *, threshold: int | None = None
) -> list[NoteKind]:
    """Decide whether each note is a strum, HOPO or tap.

    A note is naturally a HOPO if it is a single note, is close enough to the
    previous note, and is on a different lane. Modifiers are then applied. Tap
    takes priority over the others.

    Args:
        track: A 5-fret or 6-fret track.
        tempo_map: Timing for the song.
        threshold: Largest gap in ticks that makes a natural HOPO. Uses
            ``track.hopo_threshold`` by default, or ``65/192`` of a beat if the
            track has none.

    Returns:
        One result per note, in the same order as ``track.notes``.

    Example:
        >>> from collections import Counter
        >>> counts = Counter(resolve(track, song.tempo_map))  # doctest: +SKIP
        >>> counts[NoteKind.HOPO]  # doctest: +SKIP
        412
    """
    raise NotImplementedError
