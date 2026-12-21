import importlib
import pkgutil
import subprocess
import sys
from collections.abc import Callable

import pytest

import chartography
from chartography import (
    Difficulty,
    Instrument,
    Song,
    TempoMap,
    Track,
    TrackKey,
    library,
    viz,
)
from chartography.analysis import hopo, scoring, starpower, stats, validation
from chartography.errors import MissingDependencyError
from chartography.io.midi_reader import read_midi
from chartography.model import DrumNote, Metadata
from chartography.viz import render

TEMPO = TempoMap(192)
TRACK = Track(TrackKey(Instrument.GUITAR, Difficulty.EXPERT))
DRUMS: Track[DrumNote] = Track(TrackKey(Instrument.DRUMS, Difficulty.EXPERT))
SONG = Song(Metadata(), TEMPO)
PATH = starpower.StarPowerPath()

# Remove a line when its function is implemented, and test the behaviour instead.
STUBS: dict[str, Callable[[], object]] = {
    "read_midi": lambda: read_midi(b""),
    "scan": lambda: library.scan("songs"),
    "resolve": lambda: hopo.resolve(TRACK, TEMPO),
    "summarize": lambda: stats.summarize(TRACK, TEMPO),
    "nps_curve": lambda: stats.nps_curve(TRACK, TEMPO),
    "base_score": lambda: scoring.base_score(TRACK, TEMPO),
    "star_cutoffs": lambda: scoring.star_cutoffs(TRACK, TEMPO),
    "drum_fills": lambda: starpower.drum_fills(DRUMS, TEMPO),
    "optimize": lambda: starpower.optimize(TRACK, TEMPO),
    "average_multiplier": lambda: starpower.average_multiplier(TRACK, TEMPO),
    "average_multipliers": lambda: starpower.average_multipliers(SONG),
    "validate": lambda: validation.validate(SONG),
    "locate": lambda: viz.HighwayLayout((), ()).locate(0),
    "build_layout": lambda: viz.build_layout(TRACK, TEMPO),
    "render_highway": lambda: viz.render_highway(TRACK, TEMPO),
    "render_path": lambda: viz.render_path(TRACK, TEMPO, PATH),
    "render_density": lambda: viz.render_density(TRACK, TEMPO),
}


@pytest.mark.parametrize("name", STUBS)
def test_stubs_say_they_are_not_implemented(name: str) -> None:
    with pytest.raises(NotImplementedError):
        STUBS[name]()


def test_every_module_imports() -> None:
    for module in pkgutil.walk_packages(chartography.__path__, "chartography."):
        importlib.import_module(module.name)


def test_public_names_exist() -> None:
    for name in chartography.__all__:
        assert hasattr(chartography, name)


def test_importing_does_not_load_pillow() -> None:
    code = "import sys, chartography, chartography.viz; sys.exit('PIL' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_missing_pillow_names_the_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(render, "find_spec", lambda name: None)
    with pytest.raises(MissingDependencyError, match=r"chartography\[viz\]"):
        viz.render_highway(TRACK, TEMPO)
