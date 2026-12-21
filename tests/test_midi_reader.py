from pathlib import Path
from typing import Any

import pytest

from chartography import ChartParseError, Difficulty, Instrument, Song, TrackKey, load
from chartography.io import read_midi
from chartography.model import (
    DrumFlag,
    DrumKit,
    DrumPad,
    Fret,
    GHLFret,
    Lyric,
    Metadata,
    NoteFlag,
    Phrase,
    PhraseKind,
    Section,
    TextEvent,
    TimeSignature,
    Track,
)

END = b"\xff\x2f\x00"
GUITAR = TrackKey(Instrument.GUITAR, Difficulty.EXPERT)
DRUMS = TrackKey(Instrument.DRUMS, Difficulty.EXPERT)


# --- Building MIDI files


def number(value: int) -> bytes:
    """Encode a variable-length number."""
    out = [value & 0x7F]
    while value := value >> 7:
        out.append(value & 0x7F | 0x80)
    return bytes(reversed(out))


def chunk(body: bytes, *, length: int | None = None) -> bytes:
    return b"MTrk" + (len(body) if length is None else length).to_bytes(4) + body


def header(*, resolution: int = 480, midi_format: int = 1) -> bytes:
    return b"MThd" + (6).to_bytes(4) + b"".join(x.to_bytes(2) for x in (midi_format, 1, resolution))


def text(tick: int, content: str, kind: int = 1) -> tuple[int, bytes]:
    data = content.encode()
    return tick, bytes([0xFF, kind]) + number(len(data)) + data


def note(tick: int, pitch: int, length: int = 10, velocity: int = 100) -> list[tuple[int, bytes]]:
    return [(tick, bytes([0x90, pitch, velocity])), (tick + length, bytes([0x80, pitch, 0]))]


def sysex(tick: int, difficulty: int, modifier: int, on: bool) -> tuple[int, bytes]:
    return tick, b"\xf0\x08PS\x00\x00" + bytes([difficulty, modifier, on, 0xF7])


def body(name: str | None, *events: Any) -> bytes:
    flat = [text(0, name, 3)] if name is not None else []
    for event in events:
        flat += event if isinstance(event, list) else [event]
    flat.sort(key=lambda item: item[0])
    out, now = b"", 0
    for tick, data in flat:
        out += number(tick - now) + data
        now = tick
    return out + b"\x00" + END


def read(name: str, *events: Any, ini: Metadata | None = None, extra: bytes = b"") -> Song:
    return read_midi(header() + chunk(body(name, *events)) + extra, metadata=ini)


def guitar(*events: Any, ini: Metadata | None = None) -> Track[Any]:
    return read("PART GUITAR", *events, ini=ini).tracks[GUITAR]


def drums(*events: Any, ini: Metadata | None = None) -> Track[Any]:
    return read("PART DRUMS", *events, ini=ini).tracks[DRUMS]


def spans(track: Any, kind: PhraseKind) -> list[tuple[int, int]]:
    return [(phrase.tick, phrase.end) for phrase in track.phrases if phrase.kind is kind]


# --- Files and timing


def test_tempo_and_events(tmp_path: Path) -> None:
    tempo = body(
        "tempo",
        (0, b"\xff\x51\x03" + (500_000).to_bytes(3)),
        (0, b"\xff\x58\x04\x07\x03\x18\x08"),
        (480, b"\xff\x51\x03" + (1_000_000).to_bytes(3)),
    )
    events = body(
        "EVENTS", text(0, "[section Intro]"), text(480, "[prc_verse]"), text(960, "[end]")
    )
    (tmp_path / "notes.mid").write_bytes(header() + chunk(tempo) + chunk(events))
    (tmp_path / "song.ini").write_text("[song]\nname = Example")
    song = load(tmp_path)
    assert song.metadata.name == "Example"
    assert song.tempo_map.tick_to_seconds(960) == pytest.approx(1.5)
    assert song.tempo_map.time_signatures == (TimeSignature(0, 7, 8),)
    assert song.sections == [Section(0, "Intro"), Section(480, "verse")]
    assert song.events == [TextEvent(960, "end")]
    assert song.diagnostics == []


@pytest.mark.parametrize(
    "data",
    [b"", b"hello world, not midi", header(), header(midi_format=2), header(resolution=0xE250)],
)
def test_unusable_files_raise(data: bytes) -> None:
    with pytest.raises(ChartParseError):
        read_midi(data + (chunk(body("EVENTS")) if len(data) > 14 else b""))


def test_wrong_track_length_is_recovered() -> None:
    first, second = body("PART GUITAR", note(0, 96)), body("PART BASS", note(0, 97))
    for wrong in (len(first) - 3, len(first) + 5):
        song = read_midi(header() + chunk(first, length=wrong) + chunk(second))
        assert [key.instrument for key in song.tracks] == [Instrument.GUITAR, Instrument.BASS]
        assert "damaged-midi" in [item.code for item in song.diagnostics]


def test_running_status_continues_across_other_events() -> None:
    data = b"\x00\xff\x03\x0bPART GUITAR" + b"\x00\x90\x60\x64" + b"\x00\xff\x01\x01x"
    data += b"\x0a\x60\x00" + b"\x00\x61\x64" + b"\x0a\x61\x00" + b"\x00" + END
    track = read_midi(header() + chunk(data)).tracks[GUITAR]
    assert [(n.tick, n.lanes[0][0]) for n in track.notes] == [(0, Fret.GREEN), (10, Fret.RED)]


def test_repeated_notes_end_in_order() -> None:
    on, off = b"\x90\x60\x64", b"\x80\x60\x00"
    track = guitar((0, on), (480, on), (480, off), (960, off))
    assert [(n.tick, n.lanes[0][1]) for n in track.notes] == [(0, 480), (480, 480)]


def test_unfinished_note_is_reported() -> None:
    song = read("PART GUITAR", (0, b"\x90\x60\x64"), note(0, 97), text(960, "x"))
    assert song.tracks[GUITAR].notes[0].lanes == ((Fret.RED, 0),)
    assert [item.code for item in song.diagnostics] == ["unfinished-note"]


# --- Fretted instruments


def test_difficulties_and_sustain_cutoff() -> None:
    song = read("PART GUITAR", note(0, 96, 161), note(480, 97, 162), note(0, 60))
    assert {key.difficulty for key in song.tracks} == {Difficulty.EXPERT, Difficulty.EASY}
    assert [n.lanes for n in song.tracks[GUITAR].notes] == [((Fret.GREEN, 0),), ((Fret.RED, 162),)]
    assert song.tracks[GUITAR].hopo_threshold == 161
    longer = guitar(note(0, 96, 100), ini=Metadata(sustain_cutoff=0, hopo_frequency=170))
    assert longer.notes[0].lanes == ((Fret.GREEN, 100),)
    assert longer.hopo_threshold == 170


def test_only_requested_tracks_are_read() -> None:
    data = header() + chunk(body("PART GUITAR", note(0, 96), note(0, 60)))
    assert set(read_midi(data, tracks=[GUITAR]).tracks) == {GUITAR}


def test_forcing_and_tap_markers() -> None:
    track = guitar(
        [event for tick in (0, 480, 960, 1440) for event in note(tick, 96)],
        note(0, 101),
        note(480, 102, 480),
        note(1440, 104),
    )
    assert [n.flags for n in track.notes] == [
        NoteFlag.FORCE_HOPO,
        NoteFlag.FORCE_STRUM,
        NoteFlag.NONE,  # Markers do not cover the tick they end on.
        NoteFlag.TAP,
    ]


def test_sysex_modifiers_do_not_cover_their_end() -> None:
    events = [event for tick in (0, 480) for event in note(tick, 97) + note(tick, 85)]
    song = read(
        "PART GUITAR",
        events,
        sysex(0, 0xFF, 4, True),
        sysex(480, 0xFF, 4, False),
        sysex(0, 3, 1, True),
        sysex(480, 3, 1, False),
    )
    expert = song.tracks[GUITAR].notes
    hard = song.tracks[TrackKey(Instrument.GUITAR, Difficulty.HARD)].notes
    assert [n.flags for n in expert + hard] == [NoteFlag.TAP, NoteFlag.NONE] * 2
    assert [n.lanes[0][0] for n in expert] == [Fret.OPEN, Fret.RED]
    assert [n.lanes[0][0] for n in hard] == [Fret.RED, Fret.RED]


def test_sysex_modifiers_that_touch() -> None:
    # The second one starts just before the first one ends.
    track = guitar(
        note(0, 96),
        note(480, 96),
        note(960, 96),
        sysex(0, 3, 1, True),
        sysex(480, 3, 1, True),
        sysex(480, 3, 1, False),
        sysex(959, 3, 1, False),
    )
    assert [n.lanes[0][0] for n in track.notes] == [Fret.OPEN, Fret.OPEN, Fret.GREEN]


def test_enhanced_opens_must_be_turned_on() -> None:
    song = read("PART GUITAR", note(0, 95), note(0, 96))
    assert [lane for lane, _ in song.tracks[GUITAR].notes[0].lanes] == [Fret.GREEN]
    assert song.extras[0].values == (95, 100, 10, 0)
    # Some exporters write the setting as a second track name, before the real one.
    data = body(None, text(0, "[ENHANCED_OPENS]", 3), text(0, "PART GUITAR", 3), note(0, 95))
    track = read_midi(header() + chunk(data)).tracks[GUITAR]
    assert track.notes[0].lanes == ((Fret.OPEN, 0),)


def test_six_fret_lanes() -> None:
    song = read("PART GUITAR GHL", note(0, 94), note(480, 95), note(480, 100))
    (track,) = song.tracks.values()
    assert [[lane for lane, _ in n.lanes] for n in track.notes] == [
        [GHLFret.OPEN],
        [GHLFret.WHITE_1, GHLFret.BLACK_3],
    ]


@pytest.mark.parametrize(
    ("star_power", "setting", "expected"),
    [
        (True, None, ([(480, 960)], [(0, 480), (960, 1440)])),
        (False, None, ([(0, 480), (960, 1440)], [])),
        (False, 116, ([], [(0, 480), (960, 1440)])),
        (True, 103, ([(0, 480), (960, 1440)], [])),
    ],
)
def test_solo_marker_can_mean_star_power(
    star_power: bool, setting: int | None, expected: tuple[list[Any], list[Any]]
) -> None:
    events = [note(0, 96), note(0, 103, 480), note(960, 103, 480)]
    events += [note(480, 116, 480)] if star_power else []
    track = guitar(*events, ini=Metadata(multiplier_note=setting))
    assert (spans(track, PhraseKind.STAR_POWER), spans(track, PhraseKind.SOLO)) == expected


def test_a_single_solo_is_never_star_power() -> None:
    track = guitar(note(0, 96), note(0, 103, 480))
    assert spans(track, PhraseKind.SOLO) == [(0, 480)]


def test_phrases_are_copied_to_every_difficulty_but_lanes_are_not() -> None:
    notes = [event for pitch in (60, 72, 84, 96) for event in note(0, pitch)]
    song = read(
        "PART GUITAR",
        notes,
        note(0, 116),
        note(0, 126),
        note(480, 126, velocity=45),
        note(960, 126, velocity=25),
    )
    lanes = {}
    for key, track in song.tracks.items():
        assert spans(track, PhraseKind.STAR_POWER) == [(0, 10)]
        lanes[key.difficulty.name] = [tick for tick, _ in spans(track, PhraseKind.TREMOLO)]
    assert lanes == {"EASY": [960], "MEDIUM": [960], "HARD": [480, 960], "EXPERT": [0, 480, 960]}


# --- Drums


def test_pro_drums_use_tom_markers() -> None:
    track = drums(note(0, 98), note(480, 98), note(480, 97), note(480, 110), note(960, 95))
    assert track.drum_kit is DrumKit.FOUR_LANE_PRO
    assert [n.pads for n in track.notes] == [
        ((DrumPad.YELLOW, 0, DrumFlag.CYMBAL),),
        ((DrumPad.RED, 0, DrumFlag.NONE), (DrumPad.YELLOW, 0, DrumFlag.NONE)),
        ((DrumPad.KICK, 0, DrumFlag.DOUBLE_KICK),),
    ]


def test_dynamics_must_be_turned_on() -> None:
    hits = [note(0, 97, velocity=1), note(480, 97, velocity=127), note(960, 97)]
    assert {pads[0][2] for pads in (n.pads for n in drums(*hits).notes)} == {DrumFlag.NONE}
    on = drums(*hits, text(0, "[ENABLE_CHART_DYNAMICS]"))
    assert [n.pads[0][2] for n in on.notes] == [DrumFlag.GHOST, DrumFlag.ACCENT, DrumFlag.NONE]


@pytest.mark.parametrize(
    ("events", "ini", "kit"),
    [
        ([note(0, 97)], Metadata(), DrumKit.FOUR_LANE),
        ([note(0, 101)], Metadata(), DrumKit.FIVE_LANE),
        ([note(0, 97, 480)], Metadata(), DrumKit.FOUR_LANE),
        ([note(0, 97), note(0, 110)], Metadata(five_lane_drums=True), DrumKit.FIVE_LANE),
        ([note(0, 97)], Metadata(pro_drums=True), DrumKit.FOUR_LANE_PRO),
    ],
)
def test_drum_kit_detection(events: list[Any], ini: Metadata, kit: DrumKit) -> None:
    assert drums(*events, ini=ini).drum_kit is kit


def test_fifth_lane_depends_on_the_kit() -> None:
    hits = [note(0, 100), note(0, 101)]
    assert [pad for pad, _, _ in drums(*hits).notes[0].pads] == [DrumPad.ORANGE, DrumPad.GREEN]
    four = drums(*hits, ini=Metadata(pro_drums=True))
    assert [(pad, flags) for pad, _, flags in four.notes[0].pads] == [
        (DrumPad.GREEN, DrumFlag.CYMBAL),
        (DrumPad.BLUE, DrumFlag.NONE),  # The fifth lane is always a tom.
    ]


def test_held_pads_end_when_hit_again() -> None:
    # Two notes of one pitch cannot overlap in MIDI, but both kick pitches are one pad.
    track = drums(note(0, 96, 960), note(480, 95, 240), note(1920, 96, 240), note(1920, 95, 480))
    assert [[length for _, length, _ in n.pads] for n in track.notes] == [[480], [480], [240, 480]]


def test_flams_apply_to_the_whole_chord() -> None:
    pads = drums(note(0, 96), note(0, 97), note(0, 109)).notes[0].pads
    assert [flags for _, _, flags in pads] == [DrumFlag.FLAM, DrumFlag.FLAM]


def test_fills_become_big_rock_endings_after_a_coda() -> None:
    fills = [
        event for tick in (0, 960) for pitch in range(120, 125) for event in note(tick, pitch, 480)
    ]
    coda = chunk(body("EVENTS", text(960, "[coda]")))
    song = read("PART DRUMS", note(0, 97), fills, extra=coda)
    assert spans(song.tracks[DRUMS], PhraseKind.DRUM_ACTIVATION) == [(0, 481)]
    assert spans(song.tracks[DRUMS], PhraseKind.BIG_ROCK_ENDING) == [(960, 1440)]


def test_disco_flip_swaps_red_and_yellow_on_pro_drums() -> None:
    hits = [event for tick in (0, 480, 960) for event in note(tick, 97) + note(tick, 98)]
    mix = [text(480, "[mix 3 drums2d]"), text(960, "[mix 3 drums2]"), text(0, "[mix 0 drums2d]")]
    pro = drums(*hits, *mix, ini=Metadata(pro_drums=True))
    normal = {(DrumPad.RED, DrumFlag.NONE), (DrumPad.YELLOW, DrumFlag.CYMBAL)}
    assert [{(pad, flags) for pad, _, flags in n.played} for n in pro.notes] == [normal] * 3
    assert [DrumFlag.DISCO_FLIP in n.pads[0][2] for n in pro.notes] == [False, True, False]

    red_only = drums(note(0, 97), text(0, "[mix_3_drums0d]"), ini=Metadata(pro_drums=True))
    assert red_only.notes[0].played == ((DrumPad.YELLOW, 0, DrumFlag.CYMBAL),)
    without_flip = drums(
        note(0, 97), text(0, "[mix 3 drums0dnoflip]"), ini=Metadata(pro_drums=True)
    )
    assert without_flip.notes[0].played == ((DrumPad.RED, 0, DrumFlag.NONE),)
    assert drums(note(0, 97), text(0, "[mix 3 drums0d]")).notes[0].pads[0][2] == DrumFlag.NONE


def test_only_the_first_fill_marker_counts() -> None:
    track = drums(note(0, 97), note(0, 120, 480), note(960, 121, 480))
    assert spans(track, PhraseKind.DRUM_ACTIVATION) == [(0, 481)]


# --- Vocals


def test_vocals() -> None:
    song = read(
        "PART VOCALS",
        text(0, "[play]"),
        text(0, "play", 5),
        note(0, 60, 240),
        text(480, "talk#", 5),
        note(480, 62, 240),
        text(960, "alone", 5),
        note(1440, 96),
        note(0, 105, 960),
        note(0, 106, 960),
        note(0, 116, 480),
        note(0, 1),
    )
    vocals = song.vocals[Instrument.VOCALS]
    assert [(n.tick, n.length, n.pitch, n.lyric) for n in vocals.notes] == [
        (0, 240, 60, "play"),
        (480, 240, None, "talk#"),
        (960, 0, None, "alone"),
    ]
    assert vocals.events == [TextEvent(0, "play")]
    assert vocals.percussion == [1440]
    assert vocals.phrases == [
        Phrase(0, 960, PhraseKind.LYRICS),
        Phrase(0, 480, PhraseKind.STAR_POWER),
    ]
    assert [event.values[0] for event in vocals.extras] == [1]
    assert song.lyrics == [Lyric(0, "play"), Lyric(480, "talk#"), Lyric(960, "alone")]


def test_harmonies_share_the_first_parts_phrases() -> None:
    second = chunk(body("HARM2", note(0, 64), note(0, 105, 480)))
    song = read("HARM1", note(0, 60), note(0, 105, 960), note(0, 116, 960), extra=second)
    first, other = song.vocals[Instrument.HARMONY_1], song.vocals[Instrument.HARMONY_2]
    assert other.phrases == first.phrases
    assert len(first.phrases) == 2
    assert [event.kind for event in other.extras] == ["lyrics"]


def test_unsupported_tracks_are_kept() -> None:
    song = read("VENUE", text(0, "[lighting]"), note(0, 37))
    assert {event.kind for event in song.extras} == {"text", "note"}
    assert [item.code for item in song.diagnostics] == ["unknown-section"]
