"""Loads real songs. Skipped unless CHARTOGRAPHY_CORPUS names their folders.

Uses a fixed sample unless CHARTOGRAPHY_CORPUS_FULL=1. Songs are only read.
"""

import operator
import os
import random
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from pathlib import Path
from typing import cast

import pytest

import chartography
from chartography import ChartParseError, Difficulty, Instrument, TempoMap, Track, TrackKey
from chartography.analysis.rules import CLONE_HERO
from chartography.analysis.starpower import average_multiplier
from chartography.model import DrumKit, DrumNote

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


MIDI_IS_MISSING = pytest.mark.xfail(strict=True, reason="the MIDI reader is not written yet")


@pytest.mark.parametrize("suffix", [".chart", pytest.param(".mid", marks=MIDI_IS_MISSING)])
def test_real_songs_load(suffix: str) -> None:
    charts = find_charts(suffix)
    if not charts:
        pytest.skip(f"no {suffix} files in CHARTOGRAPHY_CORPUS")
    with ProcessPoolExecutor(min(MAX_WORKERS, os.cpu_count() or 1)) as pool:
        failures = [failure for failure in pool.map(try_load, charts, chunksize=8) if failure]
    assert not failures, f"{len(failures)} of {len(charts)} failed:\n" + "\n".join(failures[:20])


def load_glitch_drums() -> tuple[Track[DrumNote], TempoMap]:
    folder = ("Portraits - Vaguely Western (FA) [Misc, Fig, Python]", "02. Glitch")
    chart = next((path for path in all_charts() if path.parts[-3:-1] == folder), None)
    if chart is None:
        pytest.skip("Portraits - Glitch is not in CHARTOGRAPHY_CORPUS")
    song = chartography.load(chart)
    drums = song.tracks[TrackKey(Instrument.DRUMS, Difficulty.EXPERT)]
    return cast(Track[DrumNote], drums), song.tempo_map


# A real full combo: no star power, every dynamic hit and double kicks on.


def test_drums_are_read_well_enough_to_match_a_real_score() -> None:
    drums, _ = load_glitch_drums()
    assert drums.drum_kit is DrumKit.FOUR_LANE_PRO
    hits = [flags for note in drums.notes for _, _, flags in note.pads]
    points = [CLONE_HERO.points_for_drum(flags, pro=True) for flags in hits]
    combo = [min(4, count // 10 + 1) for count in range(1, len(hits) + 1)]
    assert sum(points) == 98_930  # The game shows an average of 3.963x.
    assert sum(map(operator.mul, points, combo)) == 392_130


@pytest.mark.xfail(raises=NotImplementedError, strict=True, reason="scoring is not written yet")
def test_scoring_matches_a_real_score() -> None:
    drums, tempo_map = load_glitch_drums()
    result = average_multiplier(drums, tempo_map)
    assert result.score_without_sp == 392_130
    assert result.base_score == 98_930
