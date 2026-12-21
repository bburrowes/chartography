"""Working out how each fretted note is played."""

from __future__ import annotations

from chartography.model import FretNote, NoteFlag, NoteKind, TempoMap, Track


def resolve(
    track: Track[FretNote], tempo_map: TempoMap, *, threshold: int | None = None
) -> list[NoteKind]:
    """Decide whether each note is a strum, HOPO or tap.

    A note is naturally a HOPO if it is a single note, is close enough to the
    previous note, and is not a repeat of it. In MIDI charts, it must also not
    be part of a chord just before it. Modifiers are then applied. Tap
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
    if threshold is None:
        threshold = track.hopo_threshold
    if threshold is None:
        threshold = 65 * tempo_map.resolution // 192
    kinds = []
    previous: FretNote | None = None
    for note in track.notes:
        natural = False
        if previous is not None and not note.is_chord and note.tick - previous.tick <= threshold:
            lane = note.lanes[0][0]
            before = [other for other, _ in previous.lanes]
            natural = lane not in before or (track.hopo_from_chord and previous.is_chord)
        if NoteFlag.TAP in note.flags:
            kinds.append(NoteKind.TAP)
        elif NoteFlag.FORCE_HOPO in note.flags:
            kinds.append(NoteKind.HOPO)
        elif NoteFlag.FORCE_STRUM in note.flags:
            kinds.append(NoteKind.STRUM)
        else:
            hopo = natural != (NoteFlag.FLIP in note.flags)
            kinds.append(NoteKind.HOPO if hopo else NoteKind.STRUM)
        previous = note
    return kinds
