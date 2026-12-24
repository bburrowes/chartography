"""Note counts and density, and summaries of a song's tempo and vocals."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Final, cast

from chartography.analysis.hopo import resolve
from chartography.model import (
    AnyTrack,
    DrumFlag,
    DrumNote,
    Fret,
    FretNote,
    GHLFret,
    Instrument,
    NoteFlag,
    NoteKind,
    PhraseKind,
    TempoMap,
    Track,
    VocalTrack,
)

_EMPTY: Final[Mapping[str, int]] = MappingProxyType({})


def _empty() -> Mapping[str, int]:
    """An empty mapping that cannot be changed. Python 3.11 refuses one as a default."""
    return _EMPTY


# Names for people of the modifiers counted in ``TrackStats.modifiers``.
_NOTE_FLAGS: Final = {
    NoteFlag.FLIP: "Forced (flipped)",
    NoteFlag.FORCE_HOPO: "Forced HOPO",
    NoteFlag.FORCE_STRUM: "Forced strum",
    NoteFlag.TAP: "Tap",
}
_DRUM_FLAGS: Final = {
    DrumFlag.CYMBAL: "Cymbal",
    DrumFlag.ACCENT: "Accent",
    DrumFlag.GHOST: "Ghost",
    DrumFlag.DOUBLE_KICK: "Double kick",
    DrumFlag.FLAM: "Flam",
    DrumFlag.DISCO_FLIP: "Disco flip",
}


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
        open_notes: Notes with an open lane, alone or in a chord.
        lanes: How often each lane is played, by name, such as ``Green``. On
            drums, pads as played after any disco flip, with cymbals apart from
            toms: ``Yellow cymbal`` and ``Yellow``.
        modifiers: How often each modifier is charted, by name. On fretted
            instruments, notes with it, such as ``Forced HOPO``. On drums, pads
            with it, such as ``Accent``.
        phrases: Number of phrases of each kind, by ``PhraseKind`` value.
        sustain_seconds: Time spent holding sustains, counting a chord once.
        longest_sustain_seconds: The longest sustain.
        first_note_seconds: Time of the first note.
        last_note_seconds: Time of the last note.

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
    open_notes: int = 0
    lanes: Mapping[str, int] = field(default_factory=_empty)
    modifiers: Mapping[str, int] = field(default_factory=_empty)
    phrases: Mapping[str, int] = field(default_factory=_empty)
    sustain_seconds: float = 0.0
    longest_sustain_seconds: float = 0.0
    first_note_seconds: float = 0.0
    last_note_seconds: float = 0.0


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
    lanes: Counter[str] = Counter()
    modifiers: Counter[str] = Counter()
    opens = 0
    seconds = tempo_map.tick_to_seconds
    holding, longest, held_until = 0.0, 0.0, 0.0
    for note in track.notes:
        if isinstance(note, DrumNote):
            lengths = [length for _, length, _ in note.pads]
            for pad, _, flags in note.played:
                cymbal = DrumFlag.CYMBAL in flags
                lanes[pad.value.title() + (" cymbal" if cymbal else "")] += 1
            for _, _, flags in note.pads:
                modifiers.update(name for flag, name in _DRUM_FLAGS.items() if flag in flags)
        else:
            lengths = [length for _, length in note.lanes]
            for lane, _ in note.lanes:
                lanes[_lane_name(lane)] += 1
            opens += any(lane in (Fret.OPEN, GHLFret.OPEN) for lane, _ in note.lanes)
            modifiers.update(name for flag, name in _NOTE_FLAGS.items() if flag in note.flags)
        sizes.append(len(lengths))
        held += any(lengths)
        if any(lengths):
            start = seconds(note.tick)
            end = seconds(note.tick + max(lengths))
            longest = max(longest, end - start)
            holding += max(end - max(start, held_until), 0.0)  # Overlaps count once.
            held_until = max(held_until, end)
    times = [seconds(note.tick) for note in track.notes]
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
        open_notes=opens,
        lanes=MappingProxyType(dict(lanes)),
        modifiers=MappingProxyType(dict(modifiers)),
        phrases=MappingProxyType({kind.value: count for kind, count in phrases.items()}),
        sustain_seconds=holding,
        longest_sustain_seconds=longest,
        first_note_seconds=times[0],
        last_note_seconds=times[-1],
    )


def _lane_name(lane: Fret | GHLFret) -> str:
    """``Green``, ``Open`` or ``Black 1``."""
    value: str = lane.value
    return value.replace("_", " ").capitalize()


@dataclass(frozen=True, slots=True)
class TempoStats:
    """Summary of a song's tempo and time signatures, up to its end.

    Attributes:
        lowest_bpm: Slowest tempo.
        highest_bpm: Fastest tempo.
        average_bpm: Beats per minute over the whole song, so each tempo counts
            for as long as it lasts.
        tempo_changes: Changes after the first tempo.
        time_signatures: Each time signature used, such as ``4/4``, in order of
            first use.
        time_signature_changes: Changes after the first time signature.
        anchors: Tempo changes locked to a time in the audio.
        measures: Length in measures.
        seconds: Length in seconds.

    Example:
        >>> TempoStats(120.0, 120.0, 120.0).average_bpm
        120.0
    """

    lowest_bpm: float
    highest_bpm: float
    average_bpm: float
    tempo_changes: int = 0
    time_signatures: tuple[str, ...] = ("4/4",)
    time_signature_changes: int = 0
    anchors: int = 0
    measures: float = 0.0
    seconds: float = 0.0


def tempo_stats(tempo_map: TempoMap, end_tick: int) -> TempoStats:
    """Summarise a song's tempo and time signatures.

    Args:
        tempo_map: Timing for the song.
        end_tick: Where the song ends, such as its last note. Changes after it
            are left out.

    Returns:
        The summary.

    Example:
        >>> from chartography.model import TempoChange
        >>> tempo = TempoMap(192, (TempoChange(0, 100.0), TempoChange(768, 200.0)))
        >>> stats = tempo_stats(tempo, 1536)
        >>> stats.lowest_bpm, stats.highest_bpm, round(stats.average_bpm, 1), stats.tempo_changes
        (100.0, 200.0, 133.3, 1)
    """
    tempos = [change for change in tempo_map.tempos if change.tick <= end_tick] or [
        tempo_map.tempos[0]
    ]
    signatures = [s for s in tempo_map.time_signatures if s.tick <= end_tick] or [
        tempo_map.time_signatures[0]
    ]
    seconds = tempo_map.tick_to_seconds(end_tick)
    beats = end_tick / tempo_map.resolution
    bpms = [change.bpm for change in tempos]
    return TempoStats(
        lowest_bpm=min(bpms),
        highest_bpm=max(bpms),
        average_bpm=beats / seconds * 60 if seconds > 0 else bpms[0],
        tempo_changes=sum(a.bpm != b.bpm for a, b in zip(tempos, tempos[1:], strict=False)),
        time_signatures=tuple(dict.fromkeys(f"{s.numerator}/{s.denominator}" for s in signatures)),
        time_signature_changes=sum(
            (a.numerator, a.denominator) != (b.numerator, b.denominator)
            for a, b in zip(signatures, signatures[1:], strict=False)
        ),
        anchors=sum(anchor.tick <= end_tick for anchor in tempo_map.anchors),
        measures=tempo_map.tick_to_measure(end_tick),
        seconds=seconds,
    )


@dataclass(frozen=True, slots=True)
class VocalStats:
    """Summary of one vocal part.

    Attributes:
        notes: Syllables.
        pitched: Syllables with a pitch.
        unpitched: Syllables without one: spoken, or lyrics with no notes.
        lowest_pitch: Lowest MIDI pitch, or ``None`` if none has a pitch.
        highest_pitch: Highest MIDI pitch.
        percussion: Percussion hits.
        phrases: Lyric phrases.
        star_power_phrases: Star power phrases.

    Example:
        >>> VocalStats(notes=120, pitched=110, unpitched=10).pitched
        110
    """

    notes: int = 0
    pitched: int = 0
    unpitched: int = 0
    lowest_pitch: int | None = None
    highest_pitch: int | None = None
    percussion: int = 0
    phrases: int = 0
    star_power_phrases: int = 0


def vocal_stats(part: VocalTrack) -> VocalStats:
    """Count the syllables, pitches and phrases of a vocal part.

    Args:
        part: Lead vocals or a harmony.

    Returns:
        The summary.

    Example:
        >>> from chartography.model import VocalNote
        >>> sung = [VocalNote(0, 96, 60, "Hi"), VocalNote(96, 96, None, "ya#")]
        >>> stats = vocal_stats(VocalTrack(Instrument.VOCALS, sung))
        >>> stats.pitched, stats.unpitched, stats.lowest_pitch
        (1, 1, 60)
    """
    pitches = [note.pitch for note in part.notes if note.pitch is not None]
    phrases = Counter(phrase.kind for phrase in part.phrases)
    return VocalStats(
        notes=len(part.notes),
        pitched=len(pitches),
        unpitched=len(part.notes) - len(pitches),
        lowest_pitch=min(pitches, default=None),
        highest_pitch=max(pitches, default=None),
        percussion=len(part.percussion),
        phrases=phrases[PhraseKind.LYRICS],
        star_power_phrases=phrases[PhraseKind.STAR_POWER],
    )


def nps_curve(
    track: AnyTrack | VocalTrack, tempo_map: TempoMap, *, window: float = 1.0
) -> list[tuple[float, float]]:
    """Measure notes per second through a track or a vocal part.

    Args:
        track: Track to measure, or lead vocals or a harmony, whose notes are
            its syllables.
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
