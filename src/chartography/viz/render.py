"""Drawing highways, star power paths and density graphs with Pillow."""

from __future__ import annotations

import re
from importlib.util import find_spec
from typing import TYPE_CHECKING

from chartography.analysis.rules import CLONE_HERO, ScoringRules
from chartography.analysis.starpower import PERFECT, PathSettings, StarPowerPath
from chartography.analysis.stats import nps_curve
from chartography.errors import MissingDependencyError
from chartography.model import AnyTrack, Song, TempoMap
from chartography.viz.theme import DEFAULT_THEME, Theme

if TYPE_CHECKING:
    from PIL.Image import Image

_TAG = re.compile(r"</?[a-zA-Z][^<>]*>")


def _require_pillow() -> None:
    """Raise a helpful error if Pillow is not installed."""
    if find_spec("PIL") is None:
        raise MissingDependencyError(
            "Drawing needs Pillow. Install it with the extra: chartography[viz]"
        )


def _title(track: AnyTrack, song: Song | None) -> str:
    """Name the song and the track, leaving out colour markup."""
    part = track.key.instrument.value.replace("_", " ").replace("ghl", "6-fret")
    name = f"{track.key.difficulty.name.capitalize()} {part}"
    if song is None or not song.metadata.name:
        return name
    credits = " - ".join(filter(None, (song.metadata.artist, song.metadata.name)))
    return f"{_TAG.sub('', credits)} ({name})"


def render_highway(
    track: AnyTrack,
    tempo_map: TempoMap,
    *,
    song: Song | None = None,
    theme: Theme = DEFAULT_THEME,
    start: int | None = None,
    end: int | None = None,
) -> list[Image]:
    """Draw a whole chart as rows of highway.

    Shows notes with their strum, HOPO or tap shape, sustains, cymbals and
    dynamics, along with beat lines, tempo, time signatures, star power
    phrases, solos and drum fills. A label that would cover another is left out.

    Args:
        track: Track to draw.
        tempo_map: Timing for the song.
        song: Song the track is from, to show its title and practice sections.
        theme: Colours and sizes.
        start: First tick to draw. Defaults to the start of the song.
        end: First tick to leave out. Defaults to the end of the last measure.

    Returns:
        One image per page. Most charts fit on a single page.

    Raises:
        MissingDependencyError: If Pillow is not installed.
        ValueError: If there is nothing between ``start`` and ``end``.

    Example:
        >>> pages = render_highway(track, song.tempo_map, song=song)  # doctest: +SKIP
        >>> pages[0].save("chart.png")  # doctest: +SKIP
    """
    _require_pillow()
    from chartography.viz._highway import HighwayPainter

    painter = HighwayPainter(track, tempo_map, song, theme, start, end)
    return painter.paint(_title(track, song), f"{len(track.notes):,} notes")


def render_path(
    track: AnyTrack,
    tempo_map: TempoMap,
    path: StarPowerPath,
    *,
    song: Song | None = None,
    rules: ScoringRules = CLONE_HERO,
    settings: PathSettings = PERFECT,
    theme: Theme = DEFAULT_THEME,
) -> list[Image]:
    """Draw a chart with a star power path on top.

    Adds activations and a running score for each measure to the highway. The
    path notation, score and average multiplier are at the top of the first
    page. Scores include solo bonuses, and the average multiplier leaves them out.

    Args:
        track: Track to draw.
        tempo_map: Timing for the song.
        path: Path from ``chartography.analysis.starpower.optimize``.
        song: Song the track is from, to show its title and practice sections.
        rules: Scoring rules the path was made with.
        settings: Settings the path was made with.
        theme: Colours and sizes.

    Returns:
        One image per page.

    Raises:
        MissingDependencyError: If Pillow is not installed.

    Example:
        >>> from chartography.analysis.starpower import optimize
        >>> path = optimize(track, song.tempo_map)  # doctest: +SKIP
        >>> render_path(track, song.tempo_map, path)[0].save("path.png")  # doctest: +SKIP
    """
    _require_pillow()
    from chartography.viz._highway import HighwayPainter
    from chartography.viz._running_score import RunningScore

    score = RunningScore(track, tempo_map, path, rules, settings)
    summary = f"{rules.name}   Path: {path.notation or 'none'}   Score: {path.total_score:,}"
    if path.solo_bonus:
        summary += f" ({path.solo_bonus:,} from solos)"
    if score.base:
        average = int((path.score - path.note_bonus) * 1000 / score.base) / 1000
        summary += f"   Average multiplier: {average:.3f}x"
    painter = HighwayPainter(track, tempo_map, song, theme, None, None, path, score)
    return painter.paint(_title(track, song), summary)


def render_density(
    track: AnyTrack,
    tempo_map: TempoMap,
    *,
    song: Song | None = None,
    window: float = 1.0,
    theme: Theme = DEFAULT_THEME,
) -> Image:
    """Draw notes per second over time.

    Args:
        track: Track to draw.
        tempo_map: Timing for the song.
        song: Song the track is from, to show its title.
        window: Seconds to average over.
        theme: Colours and sizes.

    Returns:
        The graph.

    Raises:
        MissingDependencyError: If Pillow is not installed.
        ValueError: If ``window`` is not positive.

    Example:
        >>> render_density(track, song.tempo_map).save("density.png")  # doctest: +SKIP
    """
    _require_pillow()
    from chartography.viz._density import paint_density

    curve = nps_curve(track, tempo_map, window=window)
    return paint_density(curve, _title(track, song), window, theme)
