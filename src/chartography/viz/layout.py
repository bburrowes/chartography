"""Placing ticks on a wrapped highway. Does not need Pillow."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

from chartography.model import AnyTrack, DrumKit, DrumNote, InstrumentFamily, TempoMap
from chartography.viz.theme import DEFAULT_THEME, Theme

HEADER_HEIGHT = 84
BELOW_ROW = 36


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
        ticks_per_pixel: How many ticks one pixel covers.
        left: Where rows start, in pixels from the left edge.

    Example:
        >>> layout = HighwayLayout((Row(0, 3072, 0, 32),), ((1024, 200),), ticks_per_pixel=3.2)
        >>> layout.page_sizes
        ((1024, 200),)
    """

    rows: tuple[Row, ...]
    page_sizes: tuple[tuple[int, int], ...]
    ticks_per_pixel: float = 3.2
    left: int = 32

    def locate(self, tick: int) -> Position:
        """Find where a tick is drawn.

        Args:
            tick: Tick to find.

        Returns:
            Its position.

        Raises:
            ValueError: If the tick is outside the layout.

        Example:
            >>> layout = HighwayLayout((Row(0, 3072, 0, 32),), ((1024, 200),), ticks_per_pixel=3.2)
            >>> layout.locate(768)
            Position(page=0, x=272, y=32)
        """
        index = bisect_right(self.rows, tick, key=lambda row: row.start_tick) - 1
        if index < 0 or tick >= self.rows[index].end_tick:
            raise ValueError(f"tick {tick} is outside the layout")
        row = self.rows[index]
        x = self.left + round((tick - row.start_tick) / self.ticks_per_pixel)
        return Position(row.page, x, row.y)


def lane_count(track: AnyTrack) -> int:
    """Count the lanes drawn for a track. Kicks and open notes cross all of them.

    Args:
        track: Track to be drawn.

    Returns:
        Three for 6-fret, four for 4-lane drums, and five otherwise.

    Example:
        >>> from chartography.model import Difficulty, Instrument, Track, TrackKey
        >>> lane_count(Track(TrackKey(Instrument.BASS, Difficulty.EXPERT)))
        5
    """
    family = track.key.instrument.family
    if family is InstrumentFamily.SIX_FRET:
        return 3
    if family is InstrumentFamily.DRUMS and track.drum_kit is not DrumKit.FIVE_LANE:
        return 4
    return 5


def grid_lines(tempo_map: TempoMap, start: int, end: int) -> tuple[list[int], list[int]]:
    """Find the measure lines and the beat lines between them.

    A time signature change always starts a new measure.

    Args:
        tempo_map: Timing for the song.
        start: First tick to include.
        end: Last tick to include.

    Returns:
        Ticks of measure lines, and ticks of the other beat lines.

    Example:
        >>> grid_lines(TempoMap(192), 0, 768)
        ([0, 768], [192, 384, 576])
    """
    changes = [(0, 4, 4)]
    for item in sorted(tempo_map.time_signatures, key=lambda item: item.tick):
        if item.tick <= changes[-1][0]:
            changes.pop()
        changes.append((max(item.tick, 0), item.numerator, item.denominator))
    measures: list[int] = []
    beats: list[int] = []
    for index, (at, numerator, denominator) in enumerate(changes):
        stop = changes[index + 1][0] if index + 1 < len(changes) else end + 1
        beat = 4 * tempo_map.resolution / denominator
        count = max(int((start - at) / beat) - 1, 0)
        while (tick := round(at + count * beat)) < min(stop, end + 1):
            if tick >= start:
                (beats if count % numerator else measures).append(tick)
            count += 1
    return measures, beats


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

    Rows break on measure lines, except inside a measure too long for one row.

    Args:
        track: Track to lay out.
        tempo_map: Timing for the song.
        theme: Sizes to use.
        beats_per_row: Most quarter notes on one row.
        start: First tick to show. Defaults to the start of the song.
        end: First tick to leave out. Defaults to the end of the measure in
            which the last note or sustain ends.

    Returns:
        The layout.

    Raises:
        ValueError: If ``beats_per_row`` is not positive or the range is empty.

    Example:
        >>> from chartography.model import Difficulty, Fret, FretNote, Instrument, Track, TrackKey
        >>> key = TrackKey(Instrument.GUITAR, Difficulty.EXPERT)
        >>> track = Track(key, [FretNote(5000, ((Fret.GREEN, 0),))])
        >>> [(row.start_tick, row.end_tick) for row in build_layout(track, TempoMap(192)).rows]
        [(0, 3072), (3072, 5376)]
    """
    if beats_per_row <= 0:
        raise ValueError(f"beats_per_row must be positive, got {beats_per_row}")
    start = 0 if start is None else start
    longest = beats_per_row * tempo_map.resolution
    if end is None:
        last = _last_tick(track)
        measures, _ = grid_lines(tempo_map, last + 1, last + 1 + 64 * tempo_map.resolution)
        end = measures[0] if measures else last + 1
    if end <= start:
        raise ValueError(f"nothing to show between ticks {start} and {end}")

    measures, _ = grid_lines(tempo_map, start + 1, end - 1)
    breaks = [start]
    fits = start
    for tick in [*measures, end]:
        if tick - breaks[-1] > longest and fits > breaks[-1]:
            breaks.append(fits)
        while tick - breaks[-1] > longest:
            breaks.append(breaks[-1] + longest)
        fits = tick

    height = theme.lane_height * (lane_count(track) - 1)
    step = theme.row_gap + height + BELOW_ROW
    rows: list[Row] = []
    page_sizes = []
    page, y = 0, theme.margin + HEADER_HEIGHT + theme.row_gap
    width = 2 * theme.margin + beats_per_row * theme.beat_width
    for first, after in zip(breaks, [*breaks[1:], end], strict=True):
        if y + height + BELOW_ROW + theme.margin > theme.max_page_height and rows:
            if rows[-1].page == page:
                page_sizes.append((width, y - theme.row_gap + theme.margin))
                page, y = page + 1, theme.margin + theme.row_gap
        rows.append(Row(first, after, page, y))
        y += step
    page_sizes.append((width, y - theme.row_gap + theme.margin))
    ticks_per_pixel = tempo_map.resolution / theme.beat_width
    return HighwayLayout(tuple(rows), tuple(page_sizes), ticks_per_pixel, theme.margin)


def _last_tick(track: AnyTrack) -> int:
    """Last tick on which anything is played or held."""
    last = 0
    for note in track.notes:
        lengths = (
            (length for _, length, _ in note.pads)
            if isinstance(note, DrumNote)
            else (length for _, length in note.lanes)
        )
        last = max(last, note.tick + max(lengths, default=0))
    return last
