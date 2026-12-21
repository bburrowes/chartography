"""Note counts and density."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from typing import cast

from chartography.analysis.hopo import resolve
from chartography.model import (
    AnyTrack,
    DrumNote,
    FretNote,
    Instrument,
    NoteKind,
    PhraseKind,
    TempoMap,
    Track,
)


@dataclass(frozen=True, slots=True)
class TrackStats:
    """Summary of a track.

    Notes are counted as Clone Hero counts them. On fretted instruments a chord
    is one note. On drums every pad is a note, double kicks included, so a kick
    and a snare together are two. Everything else counts a chord once, on drums
    too: ``chords``, ``sustains`` and the notes per second.

    Attributes:
        notes: Number of notes.
        chords: Notes with more than one lane or pad.
        strums: Strummed notes. Zero for drums.
        hopos: Hammer-ons and pull-offs. Zero for drums.
        taps: Tap notes. Zero for drums.
        sustains: Notes with a length.
        duration_seconds: Time from the first note to the last.
        average_nps: Notes per second over that time, counting a chord once.
        peak_nps: Highest notes per second in any one-second window, counting
            a chord once.
        star_power_phrases: Number of star power phrases.
        solos: Number of solos.

    Example:
        >>> TrackStats(notes=100, chords=20, duration_seconds=50.0, average_nps=2.0).notes
        100
    """

    notes: int = 0
    chords: int = 0
    strums: int = 0
    hopos: int = 0
    taps: int = 0
    sustains: int = 0
    duration_seconds: float = 0.0
    average_nps: float = 0.0
    peak_nps: float = 0.0
    star_power_phrases: int = 0
    solos: int = 0


def summarize(track: AnyTrack, tempo_map: TempoMap) -> TrackStats:
    """Count the notes in a track and measure its density.

    Args:
        track: Track to summarise.
        tempo_map: Timing for the song.

    Returns:
        The summary. Every value is zero for an empty track.

    Example:
        >>> summarize(track, song.tempo_map).peak_nps  # doctest: +SKIP
        14.0
    """
    if not track.notes:
        return TrackStats()
    kinds: Counter[NoteKind] = Counter()
    if track.key.instrument is not Instrument.DRUMS:
        kinds.update(resolve(cast(Track[FretNote], track), tempo_map))
    sizes = []
    held = 0
    for note in track.notes:
        lengths = (
            [length for _, length, _ in note.pads]
            if isinstance(note, DrumNote)
            else [length for _, length in note.lanes]
        )
        sizes.append(len(lengths))
        held += any(lengths)
    times = [tempo_map.tick_to_seconds(note.tick) for note in track.notes]
    duration = times[-1] - times[0]
    most = max(bisect_left(times, time + 1.0) - index for index, time in enumerate(times))
    phrases = Counter(phrase.kind for phrase in track.phrases)
    return TrackStats(
        notes=sum(sizes) if track.key.instrument is Instrument.DRUMS else len(times),
        chords=sum(size > 1 for size in sizes),
        strums=kinds[NoteKind.STRUM],
        hopos=kinds[NoteKind.HOPO],
        taps=kinds[NoteKind.TAP],
        sustains=held,
        duration_seconds=duration,
        average_nps=len(times) / duration if duration else 0.0,
        peak_nps=float(most),
        star_power_phrases=phrases[PhraseKind.STAR_POWER],
        solos=phrases[PhraseKind.SOLO],
    )


def nps_curve(
    track: AnyTrack, tempo_map: TempoMap, *, window: float = 1.0
) -> list[tuple[float, float]]:
    """Measure notes per second through a track.

    Args:
        track: Track to measure.
        tempo_map: Timing for the song.
        window: Seconds to average over.

    Returns:
        Pairs of time in seconds and notes per second, in time order. There are
        four for each window, and each counts the notes around its own time.

    Raises:
        ValueError: If ``window`` is not positive.

    Example:
        >>> curve = nps_curve(track, song.tempo_map, window=2.0)  # doctest: +SKIP
        >>> hardest_time, nps = max(curve, key=lambda point: point[1])  # doctest: +SKIP
    """
    if window <= 0:
        raise ValueError(f"window must be positive, got {window}")
    if not track.notes:
        return []
    times = [tempo_map.tick_to_seconds(note.tick) for note in track.notes]
    step = window / 4
    curve = []
    for index in range(int((times[-1] + window / 2) / step) + 2):
        time = index * step
        first = bisect_left(times, time - window / 2)
        last = bisect_left(times, time + window / 2)
        curve.append((time, (last - first) / window))
    return curve
