from typing import Any

import pytest

from chartography import Difficulty, Instrument, Song, TempoMap, Track, TrackKey
from chartography.analysis.rules import CLONE_HERO, YARG
from chartography.analysis.starpower import PERFECT, optimize
from chartography.model import (
    DrumFlag,
    DrumKit,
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
    TimeSignature,
)
from chartography.viz import (
    Theme,
    build_layout,
    render_density,
    render_highway,
    render_path,
)
from chartography.viz._running_score import RunningScore
from chartography.viz.layout import grid_lines

pytest.importorskip("PIL")

MEASURE = 768
TEMPO = TempoMap(192)


def fretted(instrument: Instrument, lanes: list[Any], measures: int = 24) -> Track[FretNote]:
    flags = [NoteFlag.NONE, NoteFlag.FLIP, NoteFlag.TAP]
    notes = [
        FretNote(tick * 96, ((lanes[tick % len(lanes)], 48 * (tick % 3)),), flags[tick % 3])
        for tick in range(measures * 8)
    ]
    phrases = [
        Phrase(0, 400, PhraseKind.STAR_POWER),
        Phrase(MEASURE, 400, PhraseKind.STAR_POWER),
        Phrase(3 * MEASURE, 3000, PhraseKind.SOLO),
    ]
    return Track(TrackKey(instrument, Difficulty.EXPERT), notes, phrases, hopo_threshold=65)


def drums(kit: DrumKit = DrumKit.FOUR_LANE_PRO) -> Track[DrumNote]:
    flags = [DrumFlag.CYMBAL, DrumFlag.GHOST, DrumFlag.ACCENT, DrumFlag.FLAM, DrumFlag.NONE]
    pads = [DrumPad.YELLOW, DrumPad.RED, DrumPad.BLUE, DrumPad.GREEN]
    notes = [
        DrumNote(
            tick * 192,
            (
                (DrumPad.KICK, 0, DrumFlag.DOUBLE_KICK if tick % 2 else DrumFlag.NONE),
                (pads[tick % 4], 0, flags[tick % 5]),
            ),
        )
        for tick in range(80)
    ]
    phrases = [
        Phrase(0, 400, PhraseKind.STAR_POWER),
        Phrase(MEASURE, 400, PhraseKind.STAR_POWER),
        Phrase(5 * MEASURE, 385, PhraseKind.DRUM_ACTIVATION),
    ]
    key = TrackKey(Instrument.DRUMS, Difficulty.EXPERT)
    return Track(key, notes, phrases, drum_kit=kit)


TRACKS = {
    "guitar": fretted(Instrument.GUITAR, list(Fret)),
    "six fret": fretted(Instrument.GHL_GUITAR, list(GHLFret)),
    "drums": drums(),
    "five lane": drums(DrumKit.FIVE_LANE),
}


# --- Layout


def test_measures_restart_at_time_signatures() -> None:
    tempo_map = TempoMap(192, time_signatures=(TimeSignature(0, 4), TimeSignature(960, 7, 8)))
    measures, beats = grid_lines(tempo_map, 0, 960 + 672)
    assert measures == [0, 768, 960, 1632]
    assert beats[:3] == [192, 384, 576]
    assert beats[-1] == 1632 - 96


def test_rows_break_on_measures() -> None:
    three = TempoMap(192, time_signatures=(TimeSignature(0, 7),))
    layout = build_layout(TRACKS["guitar"], three)
    sizes = {row.end_tick - row.start_tick for row in layout.rows[:-1]}
    assert sizes == {2 * 7 * 192}  # A third measure would not fit in 16 beats.
    for before, after in zip(layout.rows, layout.rows[1:], strict=False):
        assert before.end_tick == after.start_tick


def test_a_measure_too_long_for_a_row_is_split() -> None:
    long = TempoMap(192, time_signatures=(TimeSignature(0, 20),))
    rows = build_layout(TRACKS["guitar"], long, end=20 * 192).rows
    assert [(row.start_tick, row.end_tick) for row in rows] == [(0, 3072), (3072, 3840)]


def test_long_charts_use_several_pages() -> None:
    theme = Theme(max_page_height=600)
    layout = build_layout(TRACKS["guitar"], TEMPO, theme=theme)
    assert len(layout.page_sizes) > 1
    assert all(height <= 600 for _, height in layout.page_sizes)
    assert {row.page for row in layout.rows} == set(range(len(layout.page_sizes)))
    pages = render_highway(TRACKS["guitar"], TEMPO, theme=theme)
    assert [page.size for page in pages] == list(layout.page_sizes)


def test_locate() -> None:
    layout = build_layout(TRACKS["guitar"], TEMPO)
    first, second = layout.locate(0), layout.locate(4 * MEASURE + 192)
    assert (second.x - first.x, second.y > first.y) == (60, True)
    with pytest.raises(ValueError, match="outside"):
        layout.locate(10**9)


def test_layout_rejects_bad_ranges() -> None:
    with pytest.raises(ValueError, match="beats_per_row"):
        build_layout(TRACKS["guitar"], TEMPO, beats_per_row=0)
    with pytest.raises(ValueError, match="nothing to show"):
        build_layout(TRACKS["guitar"], TEMPO, start=100, end=100)


# --- Images


@pytest.mark.parametrize("name", TRACKS)
def test_draws_every_kind_of_track(name: str) -> None:
    track = TRACKS[name]
    tempo_map = TempoMap(192, (TempoChange(0, 120), TempoChange(960, 133.5)))
    song = Song(
        Metadata(name="<color=#ff0000>Example</color>", artist="Someone"),
        tempo_map,
        sections=[Section(0, "Intro"), Section(10, "Too close"), Section(3000, "Verse")],
    )
    (highway,) = render_highway(track, tempo_map, song=song)
    path = optimize(track, tempo_map)
    assert path.activations
    (with_path,) = render_path(track, tempo_map, path, song=song)
    assert highway.size == with_path.size
    assert highway.tobytes() != with_path.tobytes()


def test_activation_is_shaded_where_the_layout_says() -> None:
    track = TRACKS["drums"]
    path = optimize(track, TEMPO)
    (image,) = render_path(track, TEMPO, path)
    # Between two beats and two lanes, in the middle of the activation.
    place = build_layout(track, TEMPO).locate(path.activations[0].start_tick + MEASURE + 96)
    red, green, blue = image.getpixel((place.x, place.y + 7))[:3]
    assert blue > green > red
    (plain,) = render_highway(track, TEMPO)
    assert plain.getpixel((place.x, place.y + 7)) == (255, 255, 255)


def test_empty_track_and_ranges() -> None:
    empty: Track[FretNote] = Track(TrackKey(Instrument.GUITAR, Difficulty.EXPERT))
    assert len(render_highway(empty, TEMPO)) == 1
    assert render_density(empty, TEMPO).size == (1200, 360)
    short = render_highway(TRACKS["guitar"], TEMPO, start=MEASURE, end=2 * MEASURE)
    assert short[0].height < render_highway(TRACKS["guitar"], TEMPO)[0].height


def test_density_graph() -> None:
    assert render_density(TRACKS["guitar"], TEMPO).size == (1200, 360)
    with pytest.raises(ValueError, match="window"):
        render_density(TRACKS["guitar"], TEMPO, window=0)


@pytest.mark.parametrize("rules", [CLONE_HERO, YARG])
@pytest.mark.parametrize("name", TRACKS)
def test_running_score_ends_at_the_path_score(name: str, rules: Any) -> None:
    track = TRACKS[name]
    path = optimize(track, TEMPO, rules=rules)
    score = RunningScore(track, TEMPO, path, rules, PERFECT)
    ticks = range(0, 30 * MEASURE, 192)
    values = [score.before(tick) for tick in ticks]
    assert values[0] == 0
    assert values == sorted(values)
    assert values[-1] == path.total_score  # Solo bonuses included.


def test_running_score_adds_a_solo_after_its_last_note() -> None:
    green = ((Fret.GREEN, 0),)
    notes = [FretNote(tick, green) for tick in (0, 192, 384, 576)]
    track = Track(
        TrackKey(Instrument.GUITAR, Difficulty.EXPERT),
        notes,
        [Phrase(192, 200, PhraseKind.SOLO)],  # The notes at 192 and 384.
        hopo_threshold=65,
    )
    path = optimize(track, TEMPO)
    score = RunningScore(track, TEMPO, path, CLONE_HERO, PERFECT)
    plain = Track(track.key, notes, hopo_threshold=65)
    without = RunningScore(plain, TEMPO, optimize(plain, TEMPO), CLONE_HERO, PERFECT)
    assert path.solo_bonus == 200
    # Awarded once the solo's last note, at 384, is hit.
    assert [score.before(t) - without.before(t) for t in (0, 384, 385, 10_000)] == [0, 0, 200, 200]
    assert score.before(10_000) == path.total_score == path.score + 200
