from dataclasses import FrozenInstanceError

import pytest

from chartography.analysis.rules import CLONE_HERO, YARG, ScoringRules
from chartography.analysis.starpower import (
    Activation,
    MultiplierResult,
    PathSettings,
    StarPowerPath,
    activation_pad,
)
from chartography.model import (
    Difficulty,
    DrumFlag,
    DrumKit,
    DrumNote,
    DrumPad,
    Fret,
    FretNote,
    Instrument,
    InstrumentFamily,
    Lyric,
    Metadata,
    NoteFlag,
    Phrase,
    PhraseKind,
    Song,
    TempoMap,
    Track,
    TrackKey,
    VocalNote,
    VocalTrack,
)


@pytest.fixture
def song() -> Song:
    guitar = TrackKey(Instrument.GUITAR, Difficulty.EXPERT)
    drums = TrackKey(Instrument.DRUMS, Difficulty.EXPERT)
    chord = FretNote(0, ((Fret.GREEN, 0), (Fret.RED, 192)), NoteFlag.FLIP)
    hit = DrumNote(0, ((DrumPad.KICK, 0, DrumFlag.NONE), (DrumPad.YELLOW, 0, DrumFlag.CYMBAL)))
    return Song(
        metadata=Metadata(name="Example"),
        tempo_map=TempoMap(192),
        tracks={
            guitar: Track(guitar, [chord], [Phrase(0, 192, PhraseKind.SOLO)], hopo_threshold=65),
            drums: Track(drums, [hit], drum_kit=DrumKit.FOUR_LANE_PRO),
        },
        vocals={
            Instrument.VOCALS: VocalTrack(Instrument.VOCALS, [VocalNote(0, 96, 60, "Oh")]),
        },
        lyric_events=[Lyric(0, "global")],
    )


def test_song_holds_each_kind_of_track(song: Song) -> None:
    guitar = song.tracks[TrackKey(Instrument.GUITAR, Difficulty.EXPERT)]
    drums = song.tracks[TrackKey(Instrument.DRUMS, Difficulty.EXPERT)]
    assert guitar.notes[0].is_chord
    assert guitar.phrases[0].kind is PhraseKind.SOLO
    assert drums.phrases == []
    assert drums.drum_kit is DrumKit.FOUR_LANE_PRO


def test_lyrics_prefer_vocals_then_fall_back(song: Song) -> None:
    assert song.lyrics == [Lyric(0, "Oh")]
    song.vocals[Instrument.VOCALS].notes.clear()
    assert song.lyrics == [Lyric(0, "global")]
    song.lyrics.clear()
    assert song.lyric_events == [Lyric(0, "global")]


def test_notes_are_immutable() -> None:
    note = FretNote(0, ((Fret.OPEN, 0),))
    with pytest.raises(FrozenInstanceError):
        note.tick = 1  # type: ignore[misc]


def test_every_instrument_has_the_right_family() -> None:
    families = {family: set() for family in InstrumentFamily}
    for instrument in Instrument:
        families[instrument.family].add(instrument)
    assert [len(families[family]) for family in InstrumentFamily] == [5, 5, 1, 4]


def test_difficulties_are_ordered() -> None:
    assert sorted(Difficulty, reverse=True)[0] is Difficulty.EXPERT


@pytest.mark.parametrize("resolution", [0, -192])
def test_tempo_map_rejects_bad_resolution(resolution: int) -> None:
    with pytest.raises(ValueError, match="resolution"):
        TempoMap(resolution)


@pytest.mark.parametrize("value", [-0.1, 1.1])
def test_path_settings_reject_out_of_range(value: float) -> None:
    with pytest.raises(ValueError, match="squeeze"):
        PathSettings(squeeze=value)


@pytest.mark.parametrize(
    ("rules", "flags", "pro", "dynamics", "points"),
    [
        (CLONE_HERO, DrumFlag.NONE, True, True, 50),
        (CLONE_HERO, DrumFlag.CYMBAL, True, True, 65),
        (CLONE_HERO, DrumFlag.CYMBAL, False, True, 50),
        (CLONE_HERO, DrumFlag.GHOST, True, True, 100),
        (CLONE_HERO, DrumFlag.GHOST, True, False, 50),
        (CLONE_HERO, DrumFlag.CYMBAL | DrumFlag.ACCENT, True, True, 130),
        (YARG, DrumFlag.CYMBAL, True, True, 60),
        (YARG, DrumFlag.ACCENT, False, True, 75),
    ],
)
def test_drum_points(
    rules: ScoringRules, flags: DrumFlag, pro: bool, dynamics: bool, points: int
) -> None:
    assert rules.points_for_drum(flags, pro=pro, dynamics=dynamics) == points


@pytest.mark.parametrize(
    ("pads", "expected"),
    [
        ([DrumPad.GREEN, DrumPad.KICK], DrumPad.GREEN),
        ([DrumPad.YELLOW, DrumPad.RED], DrumPad.YELLOW),
        ([DrumPad.ORANGE, DrumPad.GREEN, DrumPad.BLUE], DrumPad.GREEN),
        ([DrumPad.KICK, DrumPad.RED], DrumPad.RED),
        ([DrumPad.KICK], DrumPad.KICK),
    ],
)
def test_activation_pad_is_rightmost_and_prefers_pads(
    pads: list[DrumPad], expected: DrumPad
) -> None:
    note = DrumNote(0, tuple((pad, 0, DrumFlag.NONE) for pad in pads))
    assert activation_pad(note) is expected


def test_drum_path_notation_counts_skipped_fills() -> None:
    early = Activation(0, 768, phrases=2, skipped_fills=0, needs_early_hit=True)
    later = Activation(3072, 3840, phrases=3, overlapped=1, skipped_fills=2)
    assert StarPowerPath((early, later), unused_phrases=1).notation == "0(E)-2"


def test_empty_track_has_no_average_multiplier() -> None:
    result = MultiplierResult(0, 0, 0)
    assert result.average is None
    assert result.average_without_sp is None
