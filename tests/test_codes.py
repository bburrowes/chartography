"""Checks the code tables against values seen in real charts."""

from chartography.io import _chart_codes as chart
from chartography.io import _midi_codes as midi
from chartography.model import Difficulty, DrumFlag, Fret, GHLFret, Instrument, TrackKey


def test_chart_section_names() -> None:
    assert len(chart.TRACK_SECTIONS) == 4 * 11
    assert chart.TRACK_SECTIONS["ExpertSingle"] == TrackKey(Instrument.GUITAR, Difficulty.EXPERT)
    assert chart.TRACK_SECTIONS["HardGHLCoop"] == TrackKey(
        Instrument.GHL_COOP_GUITAR, Difficulty.HARD
    )


def test_chart_note_numbers_cover_the_survey() -> None:
    assert set(chart.FRET_NOTES) | set(chart.FRET_MODIFIERS) == set(range(8))
    assert set(chart.GHL_NOTES) | set(chart.FRET_MODIFIERS) == set(range(9))
    drums = set(chart.FIVE_LANE_NOTES) | {chart.DOUBLE_KICK_NOTE} | set(chart.DRUM_MODIFIERS)
    assert drums == {*range(6), 32, *range(34, 39), *range(40, 45), 66, 67, 68}


def test_chart_drum_modifiers_target_the_right_lane() -> None:
    assert chart.DRUM_MODIFIERS[34] == (1, DrumFlag.ACCENT)
    assert chart.DRUM_MODIFIERS[44] == (5, DrumFlag.GHOST)
    assert chart.DRUM_MODIFIERS[66] == (2, DrumFlag.CYMBAL)


def test_midi_pitches() -> None:
    expert = midi.DIFFICULTY_BASES[Difficulty.EXPERT]
    easy = midi.DIFFICULTY_BASES[Difficulty.EASY]
    assert midi.FRET_OFFSETS[96 - expert] is Fret.GREEN
    assert midi.FRET_OFFSETS[59 - easy] is Fret.OPEN
    assert midi.GHL_OFFSETS[94 - expert] is GHLFret.OPEN
    assert midi.GHL_OFFSETS[100 - expert] is GHLFret.BLACK_3


def test_every_lane_is_reachable() -> None:
    assert set(chart.FRET_NOTES.values()) == set(midi.FRET_OFFSETS.values()) == set(Fret)
    assert set(chart.GHL_NOTES.values()) == set(midi.GHL_OFFSETS.values()) == set(GHLFret)


def test_midi_difficulties_do_not_overlap() -> None:
    for lanes in (midi.FRET_OFFSETS, midi.GHL_OFFSETS):
        offsets = [*lanes, *midi.FRET_MODIFIER_OFFSETS]
        pitches = [base + offset for base in midi.DIFFICULTY_BASES.values() for offset in offsets]
        assert len(pitches) == len(set(pitches))
