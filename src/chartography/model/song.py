"""The top-level object for a loaded chart."""

from __future__ import annotations

from dataclasses import dataclass, field

from chartography.errors import Diagnostic
from chartography.model.enums import Instrument
from chartography.model.events import Lyric, RawEvent, Section, TextEvent
from chartography.model.metadata import Metadata
from chartography.model.timing import TempoMap
from chartography.model.track import AnyTrack, TrackKey, VocalTrack


@dataclass(slots=True)
class Song:
    """A complete chart, independent of the file format it came from.

    Data here applies to the whole song. Data for one instrument and difficulty,
    such as solos and star power, is on the ``Track``.

    Attributes:
        metadata: Title, artist and settings.
        tempo_map: Tempo and time signatures.
        tracks: Instrument tracks by instrument and difficulty.
        vocals: Lead vocals and harmonies by instrument.
        sections: Practice sections sorted by tick.
        lyric_events: Lyrics stored as global events. Use ``lyrics`` to read
            lyrics, since it also covers vocal tracks.
        events: Other global text events, including lyric phrase boundaries
            from ``.chart`` files.
        extras: Unrecognised events.
        diagnostics: Problems found while loading.

    Example:
        >>> song = Song(Metadata(name="Example"), TempoMap(192))
        >>> song.tracks
        {}
    """

    metadata: Metadata
    tempo_map: TempoMap
    tracks: dict[TrackKey, AnyTrack] = field(default_factory=dict)
    vocals: dict[Instrument, VocalTrack] = field(default_factory=dict)
    sections: list[Section] = field(default_factory=list)
    lyric_events: list[Lyric] = field(default_factory=list)
    events: list[TextEvent] = field(default_factory=list)
    extras: list[RawEvent] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)

    @property
    def lyrics(self) -> list[Lyric]:
        """Lyrics for the song, wherever the file stored them.

        Returns:
            Lyrics from the lead vocal track if it has any, otherwise a copy of
            ``lyric_events``.

        Example:
            >>> song = Song(Metadata(), TempoMap(192), lyric_events=[Lyric(0, "Hello")])
            >>> song.lyrics
            [Lyric(tick=0, text='Hello')]
        """
        lead = self.vocals.get(Instrument.VOCALS)
        if lead is not None:
            sung = [Lyric(note.tick, note.lyric) for note in lead.notes if note.lyric]
            if sung:
                return sung
        return list(self.lyric_events)
