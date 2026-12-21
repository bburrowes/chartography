"""Checks for charting mistakes. At 150 BPM, 480 ticks are a second."""

from collections.abc import Iterable, Sequence
from typing import Any

import pytest

from chartography import Difficulty, Instrument, Severity, Song, TempoMap, Track, TrackKey
from chartography.analysis.validation import _PROBLEMS, validate
from chartography.model import (
    DrumFlag,
    DrumNote,
    DrumPad,
    Fret,
    FretNote,
    GHLFret,
    Metadata,
    NoteFlag,
    Phrase,
    PhraseKind,
    Section,
    TempoChange,
    TextEvent,
    TimeSignature,
    VocalNote,
    VocalTrack,
)

EASY, MEDIUM, HARD, EXPERT = Difficulty
G, R, Y, B, OR, OPEN = Fret.GREEN, Fret.RED, Fret.YELLOW, Fret.BLUE, Fret.ORANGE, Fret.OPEN
STAR_POWER, SOLO, FILL = PhraseKind.STAR_POWER, PhraseKind.SOLO, PhraseKind.DRUM_ACTIVATION
KICK, RED, YELLOW, BLUE = DrumPad.KICK, DrumPad.RED, DrumPad.YELLOW, DrumPad.BLUE
TEMPO = (TempoChange(0, 150),)
START = 480  # Far enough in to not be too early.


def note(tick: int, *lanes: Any, length: int = 0, flags: NoteFlag = NoteFlag.NONE) -> FretNote:
    return FretNote(START + tick, tuple((lane, length) for lane in lanes), flags)


def frets(
    *notes: FretNote,
    difficulty: Difficulty = EXPERT,
    instrument: Instrument = Instrument.GUITAR,
    phrases: Iterable[Phrase] = (),
) -> Track[FretNote]:
    chart = list(notes) or [note(0, G)]
    return Track(TrackKey(instrument, difficulty), chart, list(phrases), hopo_threshold=65)


def drums(
    *chords: Sequence[DrumPad],
    difficulty: Difficulty = EXPERT,
    phrases: Iterable[Phrase] = (),
    flags: DrumFlag = DrumFlag.NONE,
    gap: int = 480,
) -> Track[DrumNote]:
    chart = [
        DrumNote(START + index * gap, tuple((pad, 0, flags) for pad in pads))
        for index, pads in enumerate(chords)
    ]
    return Track(TrackKey(Instrument.DRUMS, difficulty), chart, list(phrases))


def song(*tracks: Track[Any], **changes: Any) -> Song:
    values: dict[str, Any] = {
        "metadata": Metadata(name="Example", artist="Someone", charter="Them"),
        "tempo_map": TempoMap(192, TEMPO),
        "tracks": {track.key: track for track in tracks},
        "sections": [Section(0, "Intro")],
    }
    return Song(**values | changes)


def codes(checked: Song | Track[Any]) -> list[str]:
    if isinstance(checked, Track):
        checked = song(checked)
        if not any(key.difficulty is EXPERT for key in checked.tracks):
            return [p.code for p in validate(checked) if p.code != "no-expert"]
    return [problem.code for problem in validate(checked)]


def test_a_good_song_has_no_problems() -> None:
    assert validate(song(frets(), drums([KICK, RED, YELLOW]))) == []


# --- Whole song


def test_song_problems() -> None:
    assert codes(song()) == ["no-notes"]
    assert codes(song(frets(), sections=[])) == ["no-sections"]
    assert codes(song(frets(), metadata=Metadata(name="No artist"))) == ["missing-metadata"]
    default = song(frets(note(0, G)), tempo_map=TempoMap(192))
    assert codes(default) == ["is-default-b-p-m"]


def test_vocals_count_as_something_to_play() -> None:
    def with_note(vocal: VocalNote) -> list[str]:
        part = VocalTrack(Instrument.VOCALS, [vocal])
        return codes(song(vocals={Instrument.VOCALS: part}))

    assert with_note(VocalNote(0, 96, 60, "Oh")) == []
    assert with_note(VocalNote(0, 0, None, "Oh")) == ["no-notes"]  # Only a lyric.


def test_end_events_and_lyrics() -> None:
    def with_events(*events: tuple[int, str]) -> list[str]:
        return codes(song(frets(), events=[TextEvent(tick, text) for tick, text in events]))

    assert with_events((START, "end")) == []
    assert with_events((START - 1, "end")) == ["bad-end-event"]
    assert with_events((START, "end"), (START + 1, "end")) == ["bad-end-event"]
    assert with_events((0, "lyric Oh")) == ["invalid-lyric"]


def test_time_signature_partway_through_a_measure() -> None:
    def found(*changes: TimeSignature) -> list[tuple[str, int | None]]:
        checked = song(frets(), tempo_map=TempoMap(192, TEMPO, changes))
        return [(problem.code, problem.tick) for problem in validate(checked)]

    end = 576 + 672
    assert found(TimeSignature(0, 3), TimeSignature(576, 7, 8), TimeSignature(end, 4)) == []
    code = "misaligned-time-signature"
    # A misplaced one is ignored when checking the next.
    wrong = TimeSignature(700, 5)
    assert found(TimeSignature(0, 3), wrong, TimeSignature(1152, 4)) == [(code, 700)]


def test_difficulties() -> None:
    (problem,) = validate(song(frets(difficulty=HARD)))
    assert (problem.code, problem.source) == ("no-expert", "GUITAR")
    many = [note(tick * 480, G) for tick in range(21)]
    same = song(frets(*many), frets(*many, difficulty=HARD))
    assert codes(same) == ["difficulty-not-reduced"]
    assert codes(song(frets(*many[:20]), frets(*many[:20], difficulty=HARD))) == []


def test_star_power_should_match_between_difficulties() -> None:
    expert = frets(phrases=[Phrase(START, 10, STAR_POWER)])
    longer = frets(phrases=[Phrase(START, 99, STAR_POWER)], difficulty=HARD)
    assert codes(song(expert, longer)) == []
    moved = frets(phrases=[Phrase(START - 5, 10, STAR_POWER)], difficulty=HARD)
    (problem,) = validate(song(expert, moved))
    assert (problem.code, problem.source) == ("uneven-star-power", "HARD GUITAR")


# --- Tracks


def test_early_notes() -> None:
    assert codes(frets(FretNote(479, ((G, 0),)))) == ["small-leading-silence"]
    assert codes(frets(FretNote(480, ((G, 0),)))) == []


def test_star_power_is_only_expected_in_long_tracks() -> None:
    def notes(count: int, gap: int) -> list[FretNote]:
        return [note(tick * gap, G) for tick in range(count)]

    assert codes(frets(*notes(51, 600))) == ["no-star-power"]
    assert codes(frets(*notes(50, 700))) == []
    assert codes(frets(*notes(51, 500))) == []


def test_fills_are_only_expected_with_star_power() -> None:
    long: list[list[DrumPad]] = [[RED]] * 80
    star_power = Phrase(START, 10, STAR_POWER)
    assert codes(drums(*long)) == []
    assert codes(drums(*long, phrases=[star_power])) == ["no-drum-activation-lanes"]
    assert codes(drums(*long, phrases=[star_power, Phrase(START, 10, FILL)])) == []


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        (STAR_POWER, "empty-star-power"),
        (SOLO, "empty-solo-section"),
        (PhraseKind.TRILL, "empty-flex-lane"),
    ],
)
def test_phrases_without_notes(kind: PhraseKind, code: str) -> None:
    (problem,) = validate(song(frets(phrases=[Phrase(START + 1, 50, kind)])))
    assert (problem.code, problem.tick) == (code, START + 1)
    assert problem.source == "EXPERT GUITAR"
    assert codes(frets(phrases=[Phrase(START, 50, kind)])) == []


def test_fills_shared_by_every_difficulty_may_be_empty() -> None:
    assert codes(drums([RED], phrases=[Phrase(0, 100, FILL)])) == []


def test_broken_notes() -> None:
    # A tick is 2.1 milliseconds, so 7 are just within 15.
    assert codes(frets(note(0, G), note(7, R))) == ["broken-note"]
    assert codes(frets(note(0, G), note(8, R))) == []
    assert codes(drums([RED], [YELLOW], gap=7)) == ["broken-note"]
    # An open note beside a fretted one is deliberate.
    assert codes(frets(note(0, G), note(2, OPEN))) == []
    assert codes(frets(note(0, OPEN), note(2, OPEN))) == ["broken-note"]


def test_sustain_gaps() -> None:
    # 40 milliseconds are 19.2 ticks.
    assert codes(frets(note(0, G, length=96), note(96, R))) == ["bad-sustain-gap"]
    assert codes(frets(note(0, G, length=96), note(115, R))) == ["bad-sustain-gap"]
    assert codes(frets(note(0, G, length=96), note(116, R))) == []
    assert codes(frets(note(0, G, length=96), note(48, R))) == []  # Still held.
    assert codes(frets(note(0, OPEN, length=96), note(96, R))) == []


def test_short_sustains() -> None:
    # 100 milliseconds are 48 ticks.
    assert codes(frets(note(0, G, length=47))) == ["baby-sustain"]
    assert codes(frets(note(0, G, length=48))) == []
    held = note(0, G, length=40)
    assert codes(frets(held, note(20, OPEN))) == []  # Held into a HOPO.
    strummed = note(20, OPEN, flags=NoteFlag.FLIP)
    assert codes(frets(held, strummed)) == ["baby-sustain"]


@pytest.mark.parametrize(
    ("difficulty", "lanes", "expected"),
    [
        (EXPERT, [G, OR], []),
        (EXPERT, [G, R, Y, B, OR], ["invalid-chord"]),
        (HARD, [G, OR], ["difficulty-forbidden-note"]),
        (HARD, [G, B], []),
        (MEDIUM, [G, B], ["difficulty-forbidden-note"]),
        (MEDIUM, [OR], ["difficulty-forbidden-note"]),
        (MEDIUM, [B], []),
        (EASY, [B], ["difficulty-forbidden-note"]),
        (EASY, [Y], []),
    ],
)
def test_five_fret_chords(difficulty: Difficulty, lanes: list[Fret], expected: list[str]) -> None:
    assert codes(frets(note(0, *lanes), difficulty=difficulty)) == expected


@pytest.mark.parametrize(
    ("difficulty", "lanes", "expected"),
    [
        (EXPERT, "B1 W1 B2", []),
        (EXPERT, "B2 W2 B1", ["invalid-chord"]),
        (EXPERT, "B3 W3 W2", ["invalid-chord"]),
        (EXPERT, "B1 B2 B3 W1", ["invalid-chord"]),
        (HARD, "B1 B2 B3", []),
        (HARD, "B1 B2 W3", ["difficulty-forbidden-note"]),
        (MEDIUM, "B1 W1", []),
        (MEDIUM, "B1 W2", ["difficulty-forbidden-note"]),
        (EASY, "W1 W2", []),
        (EASY, "W1 W3", ["difficulty-forbidden-note"]),
        (EASY, "B1", []),
    ],
)
def test_six_fret_chords(difficulty: Difficulty, lanes: str, expected: list[str]) -> None:
    colours = {"B": "BLACK", "W": "WHITE"}
    chord = [GHLFret[f"{colours[name[0]]}_{name[1]}"] for name in lanes.split()]
    track = frets(note(0, *chord), difficulty=difficulty, instrument=Instrument.GHL_GUITAR)
    assert codes(track) == expected


def test_drum_chords() -> None:
    assert codes(drums([RED, YELLOW, BLUE])) == ["invalid-chord"]
    assert codes(drums([KICK, RED, YELLOW], difficulty=MEDIUM)) == []
    forbidden = ["difficulty-forbidden-note"]
    assert codes(drums([KICK, RED, YELLOW], difficulty=EASY)) == forbidden
    assert codes(drums([KICK], difficulty=HARD, flags=DrumFlag.DOUBLE_KICK)) == forbidden


# --- Results


def test_problems_are_in_order_with_a_severity() -> None:
    track = frets(note(0, G), note(7, R), phrases=[Phrase(100, 10, STAR_POWER)])
    found = validate(song(track, sections=[]))
    assert [problem.tick for problem in found] == [None, 100, START + 7]
    severities = [problem.severity for problem in found]
    assert severities == [Severity.INFO, Severity.WARNING, Severity.WARNING]


def test_every_problem_is_documented_by_a_message() -> None:
    for code, (severity, message) in _PROBLEMS.items():
        assert isinstance(severity, Severity)
        assert message and code == code.lower()
