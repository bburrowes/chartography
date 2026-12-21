"""Loads real songs. Skipped unless CHARTOGRAPHY_CORPUS names their folders.

Uses a fixed sample unless CHARTOGRAPHY_CORPUS_FULL=1. Songs are only read.
"""

import json
import operator
import os
import random
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from pathlib import Path
from typing import Any, cast

import pytest

import chartography
from chartography import ChartParseError, Difficulty, Instrument, TempoMap, Track, TrackKey
from chartography.analysis.rules import CLONE_HERO
from chartography.analysis.starpower import PathSettings, average_multiplier
from chartography.model import AnyTrack, DrumKit, DrumNote, PhraseKind

CORPUS = os.environ.get("CHARTOGRAPHY_CORPUS", "")
SAMPLE_SIZE = 200
MAX_WORKERS = 4

pytestmark = pytest.mark.skipif(not CORPUS, reason="CHARTOGRAPHY_CORPUS is not set")


@cache
def all_charts() -> list[Path]:
    found = []
    for root in filter(None, CORPUS.split(os.pathsep)):
        for folder, _, files in os.walk(root):
            found += [Path(folder, f) for f in files if f.lower() in ("notes.chart", "notes.mid")]
    return sorted(found)


def find_charts(suffix: str) -> list[Path]:
    found = [path for path in all_charts() if path.suffix.lower() == suffix]
    if os.environ.get("CHARTOGRAPHY_CORPUS_FULL") != "1" and len(found) > SAMPLE_SIZE:
        found = random.Random(0).sample(found, SAMPLE_SIZE)
    return found


def try_load(path: Path) -> str | None:
    """Return a description of any failure other than a clear parse error."""
    try:
        chartography.load(path)
    except ChartParseError:
        return None
    except Exception as error:  # Any other exception type is a bug in a reader.
        return f"{path}: {error!r}"
    return None


@pytest.mark.parametrize("suffix", [".chart", ".mid"])
def test_real_songs_load(suffix: str) -> None:
    charts = find_charts(suffix)
    if not charts:
        pytest.skip(f"no {suffix} files in CHARTOGRAPHY_CORPUS")
    with ProcessPoolExecutor(min(MAX_WORKERS, os.cpu_count() or 1)) as pool:
        failures = [failure for failure in pool.map(try_load, charts, chunksize=8) if failure]
    assert not failures, f"{len(failures)} of {len(charts)} failed:\n" + "\n".join(failures[:20])


REAL_SCORES = json.loads((Path(__file__).parent / "data" / "leaderboards.json").read_text("utf-8"))


@pytest.mark.parametrize("facts", REAL_SCORES, ids=lambda f: f"{f['folder']} {f['instrument']}")
def test_scoring_agrees_with_the_leaderboards(facts: dict[str, Any]) -> None:
    """Compare with the best full combos on Clone Hero's leaderboards.

    They were played without the modifier that adds double kicks.
    """
    parts = (facts["pack"], facts["folder"])
    chart = next((path for path in all_charts() if path.parts[-3:-1] == parts), None)
    if chart is None:
        pytest.skip(f"{facts['folder']} is not in CHARTOGRAPHY_CORPUS")
    key = TrackKey(Instrument[facts["instrument"]], Difficulty.EXPERT)
    song = chartography.load(chart, tracks=[key])
    settings = PathSettings(double_kick=False)
    result = average_multiplier(song.tracks[key], song.tempo_map, settings=settings)
    assert result.base_score == facts["base_score"]
    without = result.score_without_sp - result.note_bonus
    assert without == facts["score_without_sp"]
    assert result.note_bonus == facts["note_bonus"]
    star_power = result.optimal_score - result.score_without_sp
    # Nobody can beat the best path, but on these charts someone comes close.
    assert facts["star_power"] <= star_power <= facts["star_power"] * 1.02


def load_glitch(instrument: Instrument) -> tuple[AnyTrack, TempoMap]:
    folder = ("Portraits - Vaguely Western (FA) [Misc, Fig, Python]", "02. Glitch")
    chart = next((path for path in all_charts() if path.parts[-3:-1] == folder), None)
    if chart is None:
        pytest.skip("Portraits - Glitch is not in CHARTOGRAPHY_CORPUS")
    song = chartography.load(chart)
    return song.tracks[TrackKey(instrument, Difficulty.EXPERT)], song.tempo_map


def load_glitch_drums() -> tuple[Track[DrumNote], TempoMap]:
    drums, tempo_map = load_glitch(Instrument.DRUMS)
    return cast(Track[DrumNote], drums), tempo_map


# Real full combos without star power. On drums, every dynamic was hit and double
# kicks were on.


def test_drums_are_read_well_enough_to_match_a_real_score() -> None:
    drums, _ = load_glitch_drums()
    assert drums.drum_kit is DrumKit.FOUR_LANE_PRO
    hits = [flags for note in drums.notes for _, _, flags in note.pads]
    points = [CLONE_HERO.points_for_drum(flags, pro=True) for flags in hits]
    combo = [min(4, count // 10 + 1) for count in range(1, len(hits) + 1)]
    assert sum(points) == 98_930  # The game shows an average of 3.963x.
    assert sum(map(operator.mul, points, combo)) == 392_130


def test_scoring_matches_a_real_score() -> None:
    drums, tempo_map = load_glitch_drums()
    result = average_multiplier(drums, tempo_map)
    assert result.score_without_sp == 392_130
    assert result.base_score == 98_930
    assert result.average is not None and result.average > 4


def test_guitar_scoring_matches_a_real_score() -> None:
    guitar, tempo_map = load_glitch(Instrument.GUITAR)
    solos = [phrase for phrase in guitar.phrases if phrase.kind is PhraseKind.SOLO]
    solo_notes = sum(len(guitar.between(solo.tick, solo.end)) for solo in solos)
    result = average_multiplier(guitar, tempo_map)
    # This was a bot run, which does not get the bonus for playing cleanly.
    assert result.score_without_sp - result.note_bonus + 100 * solo_notes == 184_177
