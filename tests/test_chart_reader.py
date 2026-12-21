from pathlib import Path

import pytest

from chartography import ChartParseError, Difficulty, Instrument, Song, TrackKey, load
from chartography.io import read_chart, read_ini
from chartography.io.text import decode_text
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
)

FIXTURE = Path(__file__).parent / "fixtures" / "minimal_chart"
GUITAR = TrackKey(Instrument.GUITAR, Difficulty.EXPERT)
DRUMS = TrackKey(Instrument.DRUMS, Difficulty.EXPERT)
KICK, RED, YELLOW, BLUE, GREEN = (
    DrumPad.KICK,
    DrumPad.RED,
    DrumPad.YELLOW,
    DrumPad.BLUE,
    DrumPad.GREEN,
)


def read(
    *lines: str,
    section: str = "ExpertSingle",
    song: str = "Resolution = 192",
    ini: Metadata | None = None,
) -> Song:
    body = "\n".join(lines)
    return read_chart(f"[Song]\n{{\n{song}\n}}\n[{section}]\n{{\n{body}\n}}".encode(), metadata=ini)


def codes(song: Song) -> list[str]:
    return [item.code for item in song.diagnostics]


# --- The fixture song


def test_loads_a_folder() -> None:
    song = load(FIXTURE)
    assert song.diagnostics == []
    assert song.metadata.name == "Ini name"
    assert song.metadata.raw["Name"] == "Chart name"
    assert song.metadata.difficulties == {Instrument.GUITAR: 3}
    assert song.tempo_map.time_signatures[1] == TimeSignature(768, 7, 8)
    assert song.tempo_map.tempos[1].bpm == 150.325
    assert song.sections == [Section(0, "Intro")]
    assert song.lyrics == [Lyric(768, "Hel-"), Lyric(864, "lo")]
    assert song.events == [TextEvent(768, "phrase_start"), TextEvent(960, "phrase_end")]
    assert set(song.tracks) == {GUITAR, DRUMS}


def test_guitar_notes() -> None:
    track = load(FIXTURE).tracks[GUITAR]
    assert [note.tick for note in track.notes] == [0, 48, 96, 192, 384, 576]
    assert track.notes[2].flags is NoteFlag.FLIP
    assert track.notes[3].lanes == ((Fret.GREEN, 96), (Fret.RED, 192))
    assert track.notes[4].lanes == ((Fret.OPEN, 0),)
    assert track.notes[5].flags is NoteFlag.TAP
    assert track.phrases == [
        Phrase(384, 193, PhraseKind.SOLO),
        Phrase(384, 193, PhraseKind.STAR_POWER),
    ]
    assert track.hopo_threshold == 65
    assert track.drum_kit is None


def test_drum_notes() -> None:
    track = load(FIXTURE).tracks[DRUMS]
    assert track.drum_kit is DrumKit.FOUR_LANE_PRO
    assert track.hopo_threshold is None
    assert [note.pads for note in track.notes] == [
        ((KICK, 0, DrumFlag.NONE), (YELLOW, 0, DrumFlag.CYMBAL)),
        ((KICK, 0, DrumFlag.DOUBLE_KICK),),
        ((RED, 0, DrumFlag.GHOST),),
        ((GREEN, 0, DrumFlag.NONE),),
    ]


def test_loads_only_the_requested_tracks() -> None:
    assert set(load(FIXTURE, tracks=[DRUMS]).tracks) == {DRUMS}


# --- Choosing a file


def test_prefers_notes_then_forced_charts(tmp_path: Path) -> None:
    for name in ("Song [N].chart", "Song [Y].chart"):
        (tmp_path / name).write_text(f'[Song]\n{{\nName = "{name}"\nResolution = 192\n}}')
    assert load(tmp_path).metadata.name == "Song [Y].chart"
    (tmp_path / "Notes.chart").write_text('[Song]\n{\nName = "notes"\nResolution = 192\n}')
    assert load(tmp_path).metadata.name == "notes"


def test_load_errors(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load(tmp_path)
    with pytest.raises(FileNotFoundError):
        load(tmp_path / "missing.chart")
    (tmp_path / "song.ogg").touch()
    with pytest.raises(ValueError, match="not a .chart"):
        load(tmp_path / "song.ogg")


# --- Text and song.ini


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_decodes_common_encodings(encoding: str) -> None:
    assert decode_text("Motörhead".encode(encoding)) == "Motörhead"


def test_ini_survives_damage() -> None:
    ini = read_ini(
        b"[song] =\nName = A = B\nloading_phrase = <i>one\n<color=#fff>two</color>\n"
        b"hopo_frequency =\npro_drums = Tru\nfive_lane_drums = 1\ndiff_bass = -1\ndelay = -20\n"
        b"star_power_note = 103"
    )
    assert ini.name == "A = B"
    assert ini.hopo_frequency is None
    assert ini.pro_drums is None
    assert ini.five_lane_drums is True
    assert ini.difficulties == {}
    assert ini.delay_ms == -20
    assert ini.multiplier_note == 103
    assert set(ini.raw) >= {"name", "loading_phrase", "pro_drums"}


def test_song_section_fills_gaps() -> None:
    header = 'Resolution = "480"\nYear = ", 2002"\nOffset = 0.5\nPreviewStart = 1.25'
    song = read("0 = N 0 0", song=header)
    assert song.tempo_map.resolution == 480
    assert song.metadata.year == "2002"
    assert song.metadata.delay_ms == 500
    assert song.metadata.preview_start_ms == 1250
    assert read("0 = N 0 0", song=header, ini=read_ini(b"delay = 0")).metadata.delay_ms == 0


@pytest.mark.parametrize("text", ["", "hello", "[Song]\n{\n}", "[Song]\n{\nResolution = 0\n}"])
def test_unusable_files_raise(text: str) -> None:
    with pytest.raises(ChartParseError):
        read_chart(text.encode())


# --- Notes


def test_hopo_threshold_settings() -> None:
    def threshold(ini: Metadata) -> int | None:
        return read("0 = N 0 0", song="Resolution = 480", ini=ini).tracks[GUITAR].hopo_threshold

    assert threshold(Metadata()) == 162
    assert threshold(Metadata(eighth_note_hopo=True)) == 241
    assert threshold(Metadata(hopo_frequency=170, eighth_note_hopo=True)) == 170


def test_notes_are_sorted_and_problems_are_counted() -> None:
    song = read("192 = N 1 0", "0 = N 0 0", "0 = N 0 96", "0 = N 9 0", "192 = N 9 0", "384 = N 5 0")
    track = song.tracks[GUITAR]
    assert [(note.tick, note.lanes) for note in track.notes] == [
        (0, ((Fret.GREEN, 96),)),
        (192, ((Fret.RED, 0),)),
    ]
    assert [(event.tick, event.values) for event in track.extras] == [
        (0, ("9", "0")),
        (192, ("9", "0")),
        (384, ("5", "0")),
    ]
    assert sorted(codes(song)) == ["duplicate-note", "orphan-modifier", "unknown-note"]
    assert any(item.message == "Unknown note type 9 (2 times)" for item in song.diagnostics)


def test_six_fret_lanes() -> None:
    song = read("0 = N 0 0", "0 = N 8 0", section="HardGHLGuitar")
    (track,) = song.tracks.values()
    assert track.key == TrackKey(Instrument.GHL_GUITAR, Difficulty.HARD)
    assert [lane for lane, _ in track.notes[0].lanes] == [GHLFret.WHITE_1, GHLFret.BLACK_3]


@pytest.mark.parametrize(
    ("lines", "ini", "kit"),
    [
        (["0 = N 1 0"], Metadata(), DrumKit.FOUR_LANE),
        (["0 = N 2 0", "0 = N 66 0"], Metadata(), DrumKit.FOUR_LANE_PRO),
        (["0 = N 5 0"], Metadata(), DrumKit.FIVE_LANE),
        (["0 = N 1 96"], Metadata(), DrumKit.FOUR_LANE),
        (["0 = N 5 0", "0 = N 2 9", "0 = N 66 0"], Metadata(), DrumKit.FOUR_LANE_PRO),
        (["0 = N 1 0"], Metadata(five_lane_drums=True), DrumKit.FIVE_LANE),
        (["0 = N 5 0"], Metadata(pro_drums=True), DrumKit.FOUR_LANE_PRO),
    ],
)
def test_drum_kit_detection(lines: list[str], ini: Metadata, kit: DrumKit) -> None:
    assert read(*lines, section="ExpertDrums", ini=ini).tracks[DRUMS].drum_kit is kit


def test_kit_is_the_same_for_every_difficulty() -> None:
    chart = (
        b"[Song]\n{\nResolution = 192\n}\n[EasyDrums]\n{\n0 = N 2 0\n}\n"
        b"[ExpertDrums]\n{\n0 = N 2 0\n0 = N 66 0\n}"
    )
    easy = TrackKey(Instrument.DRUMS, Difficulty.EASY)
    assert read_chart(chart, tracks=[easy]).tracks[easy].drum_kit is DrumKit.FOUR_LANE_PRO


def test_fifth_lane_depends_on_the_kit() -> None:
    lines = ["0 = N 4 0", "0 = N 5 0", "0 = N 44 0"]
    five = read(*lines, section="ExpertDrums").tracks[DRUMS]
    assert five.notes[0].pads == (
        (DrumPad.ORANGE, 0, DrumFlag.CYMBAL),  # Orange and yellow always are.
        (GREEN, 0, DrumFlag.GHOST),
    )
    four = read("0 = N 4 0", "0 = N 5 0", section="ExpertDrums", ini=Metadata(pro_drums=True))
    assert [pad for pad, _, _ in four.tracks[DRUMS].notes[0].pads] == [GREEN, BLUE]
    assert codes(four) == ["five-lane-note"]


# --- Phrases and events


def test_phrase_ends() -> None:
    song = read("0 = N 0 0", "0 = S 2 0", "0 = S 64 768", "0 = S 9 1", section="ExpertDrums")
    assert set(song.tracks[DRUMS].phrases) == {
        Phrase(0, 1, PhraseKind.STAR_POWER),
        Phrase(0, 769, PhraseKind.DRUM_ACTIVATION),
    }
    assert codes(song) == ["unknown-phrase"]


def test_overlapping_star_power_is_cut_short() -> None:
    song = read("0 = N 0 0", "0 = S 2 500", "192 = S 2 100", "192 = S 2 50", "900 = S 2 10")
    assert [(p.tick, p.end) for p in song.tracks[GUITAR].phrases] == [
        (0, 192),
        (192, 500),
        (900, 910),
    ]
    assert codes(song) == ["overlapping-phrases"]


def test_lane_played_while_held() -> None:
    song = read("0 = N 0 300", "192 = N 0 0", "192 = N 1 50")
    assert [note.lanes for note in song.tracks[GUITAR].notes] == [
        ((Fret.GREEN, 192),),
        ((Fret.GREEN, 108), (Fret.RED, 50)),
    ]
    assert codes(song) == ["overlapping-sustain"]


@pytest.mark.parametrize(
    ("lines", "solos", "problems"),
    [
        (["0 = E solo", "192 = E soloend"], [(0, 193)], []),
        (["0 = E [solo]", '192 = E "soloend"'], [(0, 193)], []),
        (["0 = E solo", "192 = E soloend", "192 = E solo", "384 = E soloend"], [(0, 192), (192, 385)], []),  # noqa: E501
        (["0 = E solo", "96 = E solo", "192 = E soloend", "384 = E soloend"], [(0, 96), (96, 385)], ["overlapping-phrases"]),  # noqa: E501
        (["96 = E solo", "96 = E soloend"], [(96, 97)], []),
        (["0 = E solo", "96 = E solo", "192 = E soloend"], [(96, 193)], ["unmatched-solo"]),
        (["0 = E soloend"], [], ["unmatched-solo"]),
        (["0 = E solo"], [], ["unmatched-solo"]),
    ],
)  # fmt: skip
def test_solos(lines: list[str], solos: list[tuple[int, int]], problems: list[str]) -> None:
    song = read(*lines)
    track = song.tracks[GUITAR]
    assert [(phrase.tick, phrase.end) for phrase in track.phrases] == solos
    assert codes(song) == problems


def test_global_events() -> None:
    song = read(
        '0 = E "section  Verse "1""',
        '96 = E "[prc_chorus_1]"',
        '192 = E "section_Bridge"',
        '288 = E "solo"',
        '384 = E "lyric_"',
        "480 = H 3 96",
        section="Events",
    )
    assert song.sections == [
        Section(0, 'Verse "1"'),
        Section(96, "chorus_1"),
        Section(192, "Bridge"),
    ]
    assert song.events == [TextEvent(288, "solo"), TextEvent(384, "lyric_")]
    assert [event.kind for event in song.extras] == ["H"]


def test_bad_lines_do_not_stop_loading() -> None:
    song = read("0 = B 0", "0 = TS 0", "x = B 120000", "0 = B 60000", "0 = Q", section="SyncTrack")
    assert song.tempo_map.tick_to_seconds(192) == pytest.approx(1)
    assert sorted(codes(song)) == ["bad-line", "unknown-event", "unknown-event", "unknown-event"]


def test_unsupported_sections_are_kept() -> None:
    song = read("0 = N 0 0", section="ExpertSingleBass")
    assert song.tracks == {}
    assert song.extras[0].source == "ExpertSingleBass"
    assert codes(song) == ["unknown-section"]
