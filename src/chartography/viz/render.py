"""Drawing highways, star power paths and density graphs with Pillow."""

from __future__ import annotations

from importlib.util import find_spec
from typing import TYPE_CHECKING

from chartography.analysis.starpower import StarPowerPath
from chartography.errors import MissingDependencyError
from chartography.model import AnyTrack, TempoMap
from chartography.viz.theme import DEFAULT_THEME, Theme

if TYPE_CHECKING:
    from PIL.Image import Image


def _require_pillow() -> None:
    """Raise a helpful error if Pillow is not installed."""
    if find_spec("PIL") is None:
        raise MissingDependencyError(
            "Drawing needs Pillow. Install it with the extra: chartography[viz]"
        )


def render_highway(
    track: AnyTrack,
    tempo_map: TempoMap,
    *,
    theme: Theme = DEFAULT_THEME,
    start: int | None = None,
    end: int | None = None,
) -> list[Image]:
    """Draw a whole chart as rows of highway.

    Shows notes with their strum, HOPO or tap shape, sustains, cymbals and
    dynamics, along with beat lines, tempo, time signatures and solos.

    Args:
        track: Track to draw.
        tempo_map: Timing for the song.
        theme: Colours and sizes.
        start: First tick to draw. Defaults to the start of the song.
        end: First tick to leave out. Defaults to just after the last note.

    Returns:
        One image per page. Most charts fit on a single page.

    Raises:
        MissingDependencyError: If Pillow is not installed.

    Example:
        >>> pages = render_highway(track, song.tempo_map)  # doctest: +SKIP
        >>> pages[0].save("chart.png")  # doctest: +SKIP
    """
    _require_pillow()
    raise NotImplementedError


def render_path(
    track: AnyTrack,
    tempo_map: TempoMap,
    path: StarPowerPath,
    *,
    theme: Theme = DEFAULT_THEME,
) -> list[Image]:
    """Draw a chart with a star power path on top.

    Adds star power phrases, activations and a running score for each measure
    to the highway. The path notation, score and average multiplier are at the
    top of the first page.

    Args:
        track: Track to draw.
        tempo_map: Timing for the song.
        path: Path from ``chartography.analysis.starpower.optimize``.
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
    raise NotImplementedError


def render_density(
    track: AnyTrack,
    tempo_map: TempoMap,
    *,
    window: float = 1.0,
    theme: Theme = DEFAULT_THEME,
) -> Image:
    """Draw notes per second over time.

    Args:
        track: Track to draw.
        tempo_map: Timing for the song.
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
    raise NotImplementedError
