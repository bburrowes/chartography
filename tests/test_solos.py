"""Solo bonuses: 100 points a note, as CHOpt has it for Clone Hero."""

import pytest

from chartography import Difficulty, Instrument, TempoMap, Track, TrackKey
from chartography.analysis.rules import CLONE_HERO, YARG
from chartography.analysis.scoring import SoloBonus, solo_bonuses
from chartography.analysis.starpower import PathSettings, average_multiplier, optimize
from chartography.model import DrumFlag, DrumNote, DrumPad, Fret, FretNote, Phrase, PhraseKind

TEMPO = TempoMap(192)
SOLO = PhraseKind.SOLO


def guitar(*phrases: Phrase) -> Track[FretNote]:
    chord = ((Fret.GREEN, 0), (Fret.RED, 0))
    notes = [FretNote(tick, chord if tick == 192 else chord[:1]) for tick in range(0, 1920, 192)]
    key = TrackKey(Instrument.GUITAR, Difficulty.EXPERT)
    return Track(key, notes, list(phrases), hopo_threshold=65)


def test_a_fretted_chord_is_one_note() -> None:
    # Notes at 0, 192 (a chord) and 384. The end of the phrase is not part of it.
    track = guitar(Phrase(0, 576, SOLO))
    assert solo_bonuses(track) == [SoloBonus(0, 384, 3, 300)]


def test_overlapping_solos_are_one_and_empty_ones_earn_nothing() -> None:
    track = guitar(
        Phrase(0, 200, SOLO),
        Phrase(100, 300, SOLO),  # Overlaps the first: 0 to 400.
        Phrase(1900, 10, SOLO),  # No notes.
        Phrase(960, 192, SOLO),
    )
    assert solo_bonuses(track) == [SoloBonus(0, 384, 3, 300), SoloBonus(960, 960, 1, 100)]


def drums() -> Track[DrumNote]:
    none, double = DrumFlag.NONE, DrumFlag.DOUBLE_KICK
    notes = [
        DrumNote(0, ((DrumPad.KICK, 0, none), (DrumPad.RED, 0, none))),
        DrumNote(192, ((DrumPad.KICK, 0, double),)),
        DrumNote(384, ((DrumPad.YELLOW, 0, DrumFlag.CYMBAL),)),
    ]
    key = TrackKey(Instrument.DRUMS, Difficulty.EXPERT)
    return Track(key, notes, [Phrase(0, 400, SOLO)])


def test_every_drum_pad_counts_and_double_kicks_only_when_played() -> None:
    assert solo_bonuses(drums()) == [SoloBonus(0, 384, 4, 400)]
    assert solo_bonuses(drums(), double_kick=False) == [SoloBonus(0, 384, 3, 300)]


@pytest.mark.parametrize("rules", [CLONE_HERO, YARG])
def test_the_path_score_includes_solos_but_the_average_does_not(rules: object) -> None:
    track = guitar(Phrase(0, 576, SOLO))
    with_solo = optimize(track, TEMPO, rules=rules)  # type: ignore[arg-type]
    without = optimize(guitar(), TEMPO, rules=rules)  # type: ignore[arg-type]
    assert with_solo.solo_bonus == 300
    assert with_solo.score == without.score
    assert with_solo.total_score == without.score + 300
    assert average_multiplier(track, TEMPO).average == average_multiplier(guitar(), TEMPO).average


def test_double_kick_setting_reaches_the_path() -> None:
    settings = PathSettings(double_kick=False)
    assert optimize(drums(), TEMPO).solo_bonus == 400
    assert optimize(drums(), TEMPO, settings=settings).solo_bonus == 300
