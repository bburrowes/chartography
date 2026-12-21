"""Placing ticks on a wrapped highway. Does not need Pillow."""

from __future__ import annotations

from dataclasses import dataclass

from chartography.model import AnyTrack, TempoMap
from chartography.viz.theme import DEFAULT_THEME, Theme


@dataclass(frozen=True, slots=True)
class Row:
    """One horizontal strip of highway.

    Attributes:
        start_tick: First tick on the row.
        end_tick: First tick after the row.
        page: Page the row is on, counted from 0.
        y: Top of the row in pixels.

    Example:
        >>> Row(start_tick=0, end_tick=3072, page=0, y=32).end_tick
        3072
    """

    start_tick: int
    end_tick: int
    page: int
    y: int


@dataclass(frozen=True, slots=True)
class Position:
    """Where a tick appears.

    Attributes:
        page: Page number, counted from 0.
        x: Distance from the left edge in pixels.
        y: Top of the row in pixels.

    Example:
        >>> Position(page=0, x=92, y=32).x
        92
    """

    page: int
    x: int
    y: int


@dataclass(frozen=True, slots=True)
class HighwayLayout:
    """Arrangement of a whole highway into rows and pages.

    Attributes:
        rows: Rows in order.
        page_sizes: Width and height of each page in pixels.

    Example:
        >>> HighwayLayout(rows=(Row(0, 3072, 0, 32),), page_sizes=((1024, 200),)).page_sizes
        ((1024, 200),)
    """

    rows: tuple[Row, ...]
    page_sizes: tuple[tuple[int, int], ...]

    def locate(self, tick: int) -> Position:
        """Find where a tick is drawn.

        Args:
            tick: Tick to find.

        Returns:
            Its position.

        Raises:
            ValueError: If the tick is outside the layout.

        Example:
            >>> layout.locate(768)  # doctest: +SKIP
            Position(page=0, x=272, y=32)
        """
        raise NotImplementedError


def build_layout(
    track: AnyTrack,
    tempo_map: TempoMap,
    *,
    theme: Theme = DEFAULT_THEME,
    beats_per_row: int = 16,
    start: int | None = None,
    end: int | None = None,
) -> HighwayLayout:
    """Split a track into rows and pages.

    Rows break on measure lines where possible.

    Args:
        track: Track to lay out.
        tempo_map: Timing for the song.
        theme: Sizes to use.
        beats_per_row: Most quarter notes on one row.
        start: First tick to show. Defaults to the start of the song.
        end: First tick to leave out. Defaults to just after the last note.

    Returns:
        The layout.

    Raises:
        ValueError: If ``beats_per_row`` is not positive or the range is empty.

    Example:
        >>> layout = build_layout(track, song.tempo_map)  # doctest: +SKIP
        >>> len(layout.page_sizes)  # doctest: +SKIP
        1
    """
    raise NotImplementedError
