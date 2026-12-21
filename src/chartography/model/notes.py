"""Note types, one for each family of instruments."""

from __future__ import annotations

from dataclasses import dataclass

from chartography.model.enums import DrumFlag, DrumPad, Fret, GHLFret, NoteFlag


@dataclass(frozen=True, slots=True)
class FretNote:
    """Everything fretted at one moment: a single note or a chord.

    Attributes:
        tick: Position of the note.
        lanes: Pairs of lane and sustain length in ticks. Lanes in a chord can
            have different lengths. An open note is a lane of its own.
        flags: Modifiers as charted. They apply to the whole chord.

    Example:
        >>> from chartography.model.enums import Fret
        >>> chord = FretNote(768, ((Fret.GREEN, 0), (Fret.RED, 192)))
        >>> chord.is_chord
        True
    """

    tick: int
    lanes: tuple[tuple[Fret | GHLFret, int], ...]
    flags: NoteFlag = NoteFlag.NONE

    @property
    def is_chord(self) -> bool:
        """Whether more than one lane is played.

        Returns:
            ``True`` for two or more lanes.

        Example:
            >>> from chartography.model.enums import Fret
            >>> FretNote(0, ((Fret.OPEN, 0),)).is_chord
            False
        """
        return len(self.lanes) > 1


@dataclass(frozen=True, slots=True)
class DrumNote:
    """Every pad hit at one moment.

    Attributes:
        tick: Position of the hit.
        pads: Triples of pad, length in ticks and modifiers. Modifiers are per
            pad, so a chord can hold a ghost and an accent. Lengths are only
            meaningful on 5-lane kits.

    Example:
        >>> from chartography.model.enums import DrumFlag, DrumPad
        >>> hit = DrumNote(0, ((DrumPad.YELLOW, 0, DrumFlag.CYMBAL | DrumFlag.GHOST),))
        >>> DrumFlag.CYMBAL in hit.pads[0][2]
        True
    """

    tick: int
    pads: tuple[tuple[DrumPad, int, DrumFlag], ...]


@dataclass(frozen=True, slots=True)
class VocalNote:
    """One sung or spoken syllable.

    Attributes:
        tick: Start of the syllable.
        length: Length in ticks. Zero when a chart has lyrics but no notes.
        pitch: MIDI pitch from 36 to 84, or ``None`` if it has no pitch.
        lyric: Text as charted, including markup such as ``-`` and ``#``.

    Example:
        >>> VocalNote(tick=768, length=96, pitch=60, lyric="Hel-").pitch
        60
    """

    tick: int
    length: int
    pitch: int | None
    lyric: str
