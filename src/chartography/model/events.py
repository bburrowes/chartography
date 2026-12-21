"""Phrases, text events and data kept without interpretation."""

from __future__ import annotations

from dataclasses import dataclass

from chartography.model.enums import PhraseKind


@dataclass(frozen=True, slots=True)
class Phrase:
    """A span of a track with a special meaning, such as star power or a solo.

    The end tick is not part of the phrase. Some file formats do include it for
    certain phrases, and the readers lengthen those by one tick to match.

    Attributes:
        tick: Start of the phrase.
        length: Length in ticks.
        kind: What the phrase means.

    Example:
        >>> from chartography.model.enums import PhraseKind
        >>> Phrase(768, 384, PhraseKind.SOLO).end
        1152
    """

    tick: int
    length: int
    kind: PhraseKind

    @property
    def end(self) -> int:
        """First tick after the phrase.

        Returns:
            The end tick.

        Example:
            >>> from chartography.model.enums import PhraseKind
            >>> Phrase(0, 192, PhraseKind.STAR_POWER).end
            192
        """
        return self.tick + self.length


@dataclass(frozen=True, slots=True)
class TextEvent:
    """Free text at a position.

    Used on both ``Song`` and ``Track``. The object that holds the event tells
    you whether it applies to the whole song or to one track.

    Attributes:
        tick: Position of the event.
        text: Text without surrounding quotes or brackets.

    Example:
        >>> TextEvent(0, "music_start").text
        'music_start'
    """

    tick: int
    text: str


@dataclass(frozen=True, slots=True)
class Section:
    """The start of a named practice section.

    Attributes:
        tick: Start of the section.
        name: Display name.

    Example:
        >>> Section(768, "Verse 1").name
        'Verse 1'
    """

    tick: int
    name: str


@dataclass(frozen=True, slots=True)
class Lyric:
    """A lyric syllable without vocal pitch.

    Attributes:
        tick: Position of the syllable.
        text: Text as charted, including markup.

    Example:
        >>> Lyric(768, "lyr-").text
        'lyr-'
    """

    tick: int
    text: str


@dataclass(frozen=True, slots=True)
class RawEvent:
    """An event the reader did not recognise, kept so nothing is lost.

    Attributes:
        tick: Position of the event.
        source: Section or MIDI track it came from.
        kind: Type code in a ``.chart`` file, or the MIDI message type.
        values: The remaining values, uninterpreted.

    Example:
        >>> RawEvent(768, "ExpertSingle", "N", ("9", "0")).values
        ('9', '0')
    """

    tick: int
    source: str
    kind: str
    values: tuple[str | int, ...] = ()
