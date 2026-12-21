"""Note types, one for each family of instruments."""

from __future__ import annotations

from collections.abc import Iterable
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

    @property
    def played(self) -> tuple[tuple[DrumPad, int, DrumFlag], ...]:
        """The pads as they are played, with any disco flip carried out.

        Disco beats are charted with the hi-hat on red and the snare on yellow.
        On pro drums, those red notes are yellow cymbals, and the yellow notes
        are red.

        Returns:
            The pads, in the same form as ``pads``.

        Example:
            >>> from chartography.model.enums import DrumFlag, DrumPad
            >>> note = DrumNote(0, ((DrumPad.RED, 0, DrumFlag.DISCO_FLIP),))
            >>> note.played
            ((<DrumPad.YELLOW: 'yellow'>, 0, <DrumFlag.CYMBAL: 1>),)
        """
        if not any(DrumFlag.DISCO_FLIP in flags for _, _, flags in self.pads):
            return self.pads
        result = []
        for pad, length, flags in self.pads:
            if DrumFlag.DISCO_FLIP in flags:
                flags &= ~(DrumFlag.DISCO_FLIP | DrumFlag.CYMBAL)
                if pad is DrumPad.RED:
                    pad, flags = DrumPad.YELLOW, flags | DrumFlag.CYMBAL
                else:
                    pad = DrumPad.RED
            result.append((pad, length, flags))
        return tuple(result)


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


def held_lengths(notes: Iterable[FretNote | DrumNote]) -> list[list[int]]:
    """Work out how long each lane is held when the same lane overlaps itself.

    Playing a lane again cuts its earlier sustain short, and the new one lasts
    until the later of the two ends. This is what Clone Hero does.

    Args:
        notes: Notes in tick order.

    Returns:
        For each note, the length of each of its lanes or pads.

    Example:
        >>> from chartography.model.enums import Fret
        >>> held = FretNote(0, ((Fret.GREEN, 300),))
        >>> again = FretNote(192, ((Fret.GREEN, 0),))
        >>> held_lengths([held, again])
        [[192], [108]]
    """
    result = []
    previous: dict[Fret | GHLFret | DrumPad, tuple[list[int], int, int]] = {}
    for note in notes:
        lanes: list[Fret | GHLFret | DrumPad]
        if isinstance(note, DrumNote):
            lanes = [pad for pad, _, _ in note.pads]
            lengths = [length for _, length, _ in note.pads]
        else:
            lanes = [lane for lane, _ in note.lanes]
            lengths = [length for _, length in note.lanes]
        result.append(lengths)
        for index, lane in enumerate(lanes):
            if lane in previous:
                earlier, slot, start = previous[lane]
                if start == note.tick:  # Both kicks at once. Follow the longer one.
                    if lengths[index] > earlier[slot]:
                        previous[lane] = (lengths, index, start)
                    continue
                overlap = start + earlier[slot] - note.tick
                if overlap > 0:
                    lengths[index] = max(lengths[index], overlap)
                    earlier[slot] = note.tick - start
            previous[lane] = (lengths, index, note.tick)
    return result
