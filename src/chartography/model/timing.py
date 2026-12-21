"""Tempo, time signatures and conversion between ticks and seconds."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property


@dataclass(frozen=True, slots=True)
class TempoChange:
    """A change of tempo.

    Attributes:
        tick: Where the tempo takes effect.
        bpm: Quarter notes per minute.

    Example:
        >>> TempoChange(tick=0, bpm=150.325).bpm
        150.325
    """

    tick: int
    bpm: float


@dataclass(frozen=True, slots=True)
class TimeSignature:
    """A change of time signature.

    Attributes:
        tick: Where the time signature takes effect.
        numerator: Beats per measure.
        denominator: Note value of one beat (4 is a quarter note). This is the
            real value, not the power of two stored in chart files.

    Example:
        >>> TimeSignature(tick=0, numerator=7, denominator=8).denominator
        8
    """

    tick: int
    numerator: int
    denominator: int = 4


@dataclass(frozen=True, slots=True)
class Anchor:
    """An editor hint that locks a tempo change to a time in the audio.

    Attributes:
        tick: Position of the anchored tempo change.
        microseconds: Audio time it is locked to.

    Example:
        >>> Anchor(tick=768, microseconds=2_250_000).microseconds
        2250000
    """

    tick: int
    microseconds: int


class _PiecewiseLinear:
    """A total that grows at a rate which changes at certain ticks."""

    def __init__(self, rates: Iterable[tuple[int, float]], *, default_rate: float) -> None:
        # Sorting is stable, so the last of several changes at one tick wins.
        by_tick = dict(sorted(rates, key=lambda item: item[0]))
        if min(by_tick, default=1) > 0:
            by_tick = {0: default_rate, **by_tick}
        self._ticks = list(by_tick)
        self._rates = list(by_tick.values())
        self._totals = [self._ticks[0] * self._rates[0]]
        for index in range(1, len(self._ticks)):
            gap = self._ticks[index] - self._ticks[index - 1]
            self._totals.append(self._totals[-1] + gap * self._rates[index - 1])

    def at(self, tick: float) -> float:
        """Total at a tick."""
        index = max(bisect_right(self._ticks, tick) - 1, 0)
        return self._totals[index] + (tick - self._ticks[index]) * self._rates[index]

    def inverse(self, total: float) -> float:
        """Tick at which a total is reached."""
        index = max(bisect_right(self._totals, total) - 1, 0)
        return self._ticks[index] + (total - self._totals[index]) / self._rates[index]


@dataclass(frozen=True)
class TempoMap:
    """All timing information for a song.

    Every position in the model is a tick. This class is the only place where
    ticks become seconds or measures. The song is 120 BPM and 4/4 until the
    first change of each kind. If two changes share a tick, the last one wins.

    Attributes:
        resolution: Ticks per quarter note. Varies between charts.
        tempos: Tempo changes.
        time_signatures: Time signature changes.
        anchors: Editor anchors. They do not affect timing.

    Raises:
        ValueError: If the resolution, a tempo or a time signature is not
            positive.

    Example:
        >>> tempo_map = TempoMap(192, (TempoChange(0, 120.0),), (TimeSignature(0, 4),))
        >>> tempo_map.resolution
        192
    """

    resolution: int
    tempos: tuple[TempoChange, ...] = (TempoChange(0, 120.0),)
    time_signatures: tuple[TimeSignature, ...] = (TimeSignature(0, 4),)
    anchors: tuple[Anchor, ...] = ()

    def __post_init__(self) -> None:
        """Reject values that would make timing meaningless."""
        if self.resolution <= 0:
            raise ValueError(f"resolution must be positive, got {self.resolution}")
        for tempo in self.tempos:
            if not tempo.bpm > 0:
                raise ValueError(f"tempo must be positive, got {tempo}")
        for signature in self.time_signatures:
            if signature.numerator <= 0 or signature.denominator <= 0:
                raise ValueError(f"time signature must be positive, got {signature}")

    @cached_property
    def _seconds(self) -> _PiecewiseLinear:
        """Seconds as a function of ticks."""
        rates = ((item.tick, 60 / (item.bpm * self.resolution)) for item in self.tempos)
        return _PiecewiseLinear(rates, default_rate=60 / (120 * self.resolution))

    @cached_property
    def _measures(self) -> _PiecewiseLinear:
        """Measures as a function of ticks."""
        rates = (
            (item.tick, item.denominator / (4 * item.numerator * self.resolution))
            for item in self.time_signatures
        )
        return _PiecewiseLinear(rates, default_rate=1 / (4 * self.resolution))

    def tick_to_seconds(self, tick: float) -> float:
        """Convert a tick to seconds from tick 0.

        The audio offset in ``Metadata`` is not applied.

        Args:
            tick: Position to convert.

        Returns:
            Seconds from tick 0.

        Example:
            >>> TempoMap(192).tick_to_seconds(384)
            1.0
        """
        return self._seconds.at(tick)

    def seconds_to_tick(self, seconds: float) -> int:
        """Convert seconds from tick 0 to the nearest tick.

        Args:
            seconds: Time to convert.

        Returns:
            The nearest tick.

        Example:
            >>> TempoMap(192).seconds_to_tick(1.0)
            384
        """
        return round(self._seconds.inverse(seconds))

    def tick_to_measure(self, tick: float) -> float:
        """Convert a tick to a position in measures, counted from 0.

        Star power drains by measures, so this respects time signatures. A
        change partway through a measure affects only the rest of it.

        Args:
            tick: Position to convert.

        Returns:
            Measures from tick 0. A half means halfway through a measure.

        Example:
            >>> TempoMap(192).tick_to_measure(1152)
            1.5
        """
        return self._measures.at(tick)

    def measure_to_tick(self, measure: float) -> int:
        """Convert a position in measures to the nearest tick.

        Args:
            measure: Measures from tick 0.

        Returns:
            The nearest tick.

        Example:
            >>> TempoMap(192).measure_to_tick(1.5)
            1152
        """
        return round(self._measures.inverse(measure))
