"""Loads official charts. Skipped unless CHARTOGRAPHY_CORPUS names folders that hold them.

Official charts never change, so the tests can rely on what is in them. Each is
known by the MD5 of its chart file, as Clone Hero's leaderboards know songs, so
the folders can be laid out in any way. Other charts in them are ignored. The
list of official charts is in data/official_charts.json, made by
tools/official_charts.py.

Uses a fixed sample unless CHARTOGRAPHY_CORPUS_FULL=1. Songs are only read.
"""

import hashlib
import json
import os
import random
from concurrent.futures import ProcessPoolExecutor
from functools import cache
from pathlib import Path
from typing import Any

import pytest

import chartography
from chartography import ChartParseError, Difficulty, Instrument, TrackKey
from chartography.analysis.starpower import PathSettings, average_multiplier
from chartography.io import choose_chart

CORPUS = os.environ.get("CHARTOGRAPHY_CORPUS", "")
DATA = Path(__file__).parent / "data"
SAMPLE_SIZE = 200
MAX_WORKERS = 4

pytestmark = pytest.mark.skipif(not CORPUS, reason="CHARTOGRAPHY_CORPUS is not set")

OFFICIAL: dict[str, str] = {
    md5: game
    for game, hashes in json.loads((DATA / "official_charts.json").read_text("utf-8")).items()
    for md5 in hashes
}


@cache
def official_charts() -> dict[str, Path]:
    """Every official chart in CHARTOGRAPHY_CORPUS, by its MD5."""
    found = {}
    for root in filter(None, CORPUS.split(os.pathsep)):
        for folder, _, names in os.walk(root):
            chosen = choose_chart(names)
            if chosen is None:
                continue
            path = Path(folder, chosen)
            md5 = hashlib.md5(path.read_bytes()).hexdigest()
            if md5 in OFFICIAL:
                found.setdefault(md5, path)
    return found


def find_charts(suffix: str) -> list[Path]:
    found = sorted(path for path in official_charts().values() if path.suffix.lower() == suffix)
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


def test_official_charts_are_known() -> None:
    assert len(OFFICIAL) > 3000  # The list was not lost or cut short.
    leaderboard = json.loads((DATA / "leaderboards.json").read_text("utf-8"))
    assert all(facts["md5"] in OFFICIAL for facts in leaderboard)


@pytest.mark.parametrize("suffix", [".chart", ".mid"])
def test_official_charts_load(suffix: str) -> None:
    charts = find_charts(suffix)
    if not charts:
        pytest.skip(f"no official {suffix} files in CHARTOGRAPHY_CORPUS")
    with ProcessPoolExecutor(min(MAX_WORKERS, os.cpu_count() or 1)) as pool:
        failures = [failure for failure in pool.map(try_load, charts, chunksize=8) if failure]
    assert not failures, f"{len(failures)} of {len(charts)} failed:\n" + "\n".join(failures[:20])


REAL_SCORES = json.loads((DATA / "leaderboards.json").read_text("utf-8"))


@pytest.mark.parametrize("facts", REAL_SCORES, ids=lambda f: f"{f['song']} {f['instrument']}")
def test_scoring_agrees_with_the_leaderboards(facts: dict[str, Any]) -> None:
    """Compare with the best full combos on Clone Hero's leaderboards.

    They were played without the modifier that adds double kicks.
    """
    chart = official_charts().get(facts["md5"])
    if chart is None:
        pytest.skip(f"{facts['song']} is not in CHARTOGRAPHY_CORPUS")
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
