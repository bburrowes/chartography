"""Tracks: the notes and phrases for one part."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Generic, TypeAlias, TypeVar

from chartography.model.enums import Difficulty, DrumKit, Instrument
from chartography.model.events import Phrase, RawEvent, TextEvent
from chartography.model.notes import DrumNote, FretNote, VocalNote

N = TypeVar("N", FretNote, DrumNote)


def _tick(note: FretNote | DrumNote) -> int:
    return note.tick


@dataclass(frozen=True, slots=True)
class TrackKey:
    """Identifies a track within a song.

    Attributes:
        instrument: The part being played.
        difficulty: The difficulty level.

    Example:
        >>> from chartography.model.enums import Difficulty, Instrument
        >>> TrackKey(Instrument.DRUMS, Difficulty.EXPERT).instrument.name
        'DRUMS'
    """

    instrument: Instrument
    difficulty: Difficulty


@dataclass(slots=True)
class Track(Generic[N]):
    """One instrument at one difficulty.

    Attributes:
        key: Which instrument and difficulty this is.
        notes: Notes sorted by tick, at most one object per tick.
        phrases: Star power, solos, activations, lanes and so on. Always
            complete for this track, even when a MIDI file shares them between
            difficulties.
        events: Text events that belong to this track.
        extras: Unrecognised events.
        hopo_threshold: Largest gap in ticks that makes a natural HOPO. Set by
            the reader, because the default depends on the file format. ``None``
            for drums.
        hopo_from_chord: Whether a note can be a natural HOPO right after a
            chord that contains it. True for ``.chart`` files but not MIDI.
        base_score_sustain: Shortest sustain in ticks that counts towards the
            base score. Shorter ones still earn points. Set for MIDI charts.
        drum_kit: Kind of kit. ``None`` for fretted instruments.

    Example:
        >>> from chartography.model.enums import Difficulty, Fret, Instrument
        >>> key = TrackKey(Instrument.GUITAR, Difficulty.EXPERT)
        >>> track = Track(key, notes=[FretNote(0, ((Fret.GREEN, 0),))], hopo_threshold=65)
        >>> len(track.notes)
        1
    """

    key: TrackKey
    notes: list[N] = field(default_factory=list)
    phrases: list[Phrase] = field(default_factory=list)
    events: list[TextEvent] = field(default_factory=list)
    extras: list[RawEvent] = field(default_factory=list)
    hopo_threshold: int | None = None
    hopo_from_chord: bool = True
    base_score_sustain: int = 0
    drum_kit: DrumKit | None = None

    def between(self, start: int, end: int) -> Sequence[N]:
        """Return the notes from ``start`` up to but not including ``end``.

        Args:
            start: First tick to include.
            end: First tick to leave out.

        Returns:
            The matching notes in order.

        Example:
            >>> from chartography.model.enums import Difficulty, Fret, Instrument
            >>> key = TrackKey(Instrument.GUITAR, Difficulty.EXPERT)
            >>> green = ((Fret.GREEN, 0),)
            >>> track = Track(key, notes=[FretNote(0, green), FretNote(768, green)])
            >>> [note.tick for note in track.between(0, 768)]
            [0]
        """
        first = bisect_left(self.notes, start, key=_tick)
        return self.notes[first : bisect_left(self.notes, end, lo=first, key=_tick)]


AnyTrack: TypeAlias = Track[FretNote] | Track[DrumNote]
"""A track for any instrument except vocals."""


@dataclass(slots=True)
class VocalTrack:
    """A lead vocal or harmony part. Vocals have no separate difficulties.

    Attributes:
        instrument: ``VOCALS`` or one of the harmony parts.
        notes: Syllables sorted by tick.
        percussion: Ticks of displayed percussion hits.
        phrases: Lyric phrases and star power.
        events: Text events that belong to this track.
        extras: Unrecognised events.

    Example:
        >>> from chartography.model.enums import Instrument
        >>> part = VocalTrack(Instrument.HARMONY_1, notes=[VocalNote(0, 96, 60, "Oh")])
        >>> part.notes[0].lyric
        'Oh'
    """

    instrument: Instrument
    notes: list[VocalNote] = field(default_factory=list)
    percussion: list[int] = field(default_factory=list)
    phrases: list[Phrase] = field(default_factory=list)
    events: list[TextEvent] = field(default_factory=list)
    extras: list[RawEvent] = field(default_factory=list)
