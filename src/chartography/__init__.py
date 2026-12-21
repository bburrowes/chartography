"""Load, analyse and draw Clone Hero and YARG charts.

Start with ``load``, which returns a ``Song``. Then pass its tracks to the
functions in ``chartography.analysis`` and ``chartography.viz``, or use
``chartography.library`` to work through a whole folder of songs. Charters can
standardise a pack before release with ``chartography.edit``.

Example:
    >>> import chartography as cg
    >>> song = cg.load("path/to/song folder")  # doctest: +SKIP
    >>> key = cg.TrackKey(cg.Instrument.GUITAR, cg.Difficulty.EXPERT)
    >>> track = song.tracks[key]  # doctest: +SKIP
"""

from chartography import analysis, edit, errors, io, library, model, viz
from chartography.analysis.rules import CLONE_HERO, YARG, ScoringRules
from chartography.errors import ChartError, ChartParseError, Diagnostic, Severity
from chartography.io import load
from chartography.model import Difficulty, Instrument, Song, TempoMap, Track, TrackKey

__all__ = [
    "CLONE_HERO",
    "YARG",
    "ChartError",
    "ChartParseError",
    "Diagnostic",
    "Difficulty",
    "Instrument",
    "ScoringRules",
    "Severity",
    "Song",
    "TempoMap",
    "Track",
    "TrackKey",
    "analysis",
    "edit",
    "errors",
    "io",
    "library",
    "load",
    "model",
    "viz",
]
