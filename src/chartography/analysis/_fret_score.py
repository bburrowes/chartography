"""Points for fretted notes and sustains in a full combo.

A sustain pays one point at a time at even steps, and the points for its last
quarter beat all at once. Long charts hold millions of these points, so they are
counted with formulas and never listed one by one.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import accumulate
from typing import Final

from chartography.analysis.rules import ScoringRules
from chartography.model import Fret, FretNote, GHLFret, Instrument, Track

_BURST_BEATS: Final = 0.25
# A short sustain is paid with its note, but has to count as coming after it.
JUST_AFTER: Final = 0.001


@dataclass(frozen=True, slots=True)
class Sustain:
    """One held length. A chord whose lanes end together has only one."""

    start: int
    length: int
    step: float  # Ticks between points.
    burst: float  # Where the remaining points are paid.
    total: int

    @property
    def end(self) -> int:
        """Tick at which the sustain ends."""
        return self.start + self.length

    def _stepped(self, ticks: float, *, inclusive: bool) -> int:
        """Count the points paid one at a time within so many ticks."""
        count = int(ticks / self.step)
        while count * self.step > ticks or (not inclusive and count * self.step == ticks):
            count -= 1
        return max(count, 0)

    def points(self, position: float, *, inclusive: bool = True) -> int:
        """Count the points paid by a position, before any multiplier."""
        if position > self.burst or (inclusive and position == self.burst):
            return self.total
        return self._stepped(position - self.start, inclusive=inclusive)

    def positions(self, stride: int) -> Iterator[float]:
        """List where points are paid, or only some of them for a larger stride."""
        before_burst = self._stepped(self.burst - self.start, inclusive=False)
        for index in range(1, before_burst + 1, stride):
            yield self.start + index * self.step
        yield self.burst


class FretScore:
    """Points earned by any position in a full combo without star power."""

    def __init__(self, track: Track[FretNote], resolution: int, rules: ScoringRules) -> None:
        self._rules = rules
        self._resolution = resolution
        lengths = _lane_lengths(track.notes)
        self.ticks = [note.tick for note in track.notes]

        limit = rules.max_multiplier
        if track.key.instrument in (Instrument.BASS, Instrument.GHL_BASS):
            limit = rules.bass_max_multiplier
        points = []
        self.bonuses: list[int] = []
        self.unmultiplied = 0
        held = 0
        self._sustains_at: list[tuple[Sustain, ...]] = []
        for count, lanes in enumerate(lengths, start=1):
            multiplier = min(count // rules.notes_per_multiplier + 1, limit)
            points.append(rules.note_points * len(lanes) * multiplier)
            self.unmultiplied += rules.note_points * len(lanes)
            # Lanes with different lengths are scored separately.
            uneven = len(set(lanes)) > 1
            scored = lanes if uneven else lanes[:1]
            held += sum(scored)
            self.bonuses.append(rules.note_bonus * (len(lanes) if uneven else 1))
            start = self.ticks[count - 1]
            self._sustains_at.append(tuple(self._sustain(start, x) for x in scored if x > 0))
        beats = rules.sustain_points_per_beat
        self.unmultiplied += -(-held * beats // resolution)  # Rounded up.

        self._note_totals = [0, *accumulate(points)]
        # The multiplier goes up at these notes, for anything paid after them.
        steps = range(rules.notes_per_multiplier - 1, len(self.ticks), rules.notes_per_multiplier)
        self._raises = [self.ticks[index] for index in steps][: limit - 1]

        # Sustains that are still held at each note, and the total of the others.
        self._held: list[tuple[Sustain, ...]] = []
        self._finished: list[int] = []
        finished = 0
        current: tuple[Sustain, ...] = ()
        for tick, new in zip(self.ticks, self._sustains_at, strict=True):
            finished += sum(self._value(s, s.end) for s in current if s.end <= tick)
            current = tuple(s for s in current if s.end > tick) + new
            self._held.append(current)
            self._finished.append(finished)
        self.bonus = sum(self.bonuses)
        self.total = self.before_position(float("inf")) + self.bonus

    def _sustain(self, start: int, length: int) -> Sustain:
        step: float = self._resolution / self._rules.sustain_points_per_beat
        if self._rules.whole_sustain_steps:
            step = float(int(step))
        step = max(step, 1.0)
        total = int(length / step)
        total += total * step < length
        burst = start + max(length - _BURST_BEATS * self._resolution, JUST_AFTER)
        return Sustain(start, length, step, burst, total)

    def _value(self, sustain: Sustain, position: float, *, inclusive: bool = True) -> int:
        """Points paid by a sustain up to a position, with the combo multiplier."""
        paid = sustain.points(position, inclusive=inclusive)
        # Every raise adds one more point for each one paid after it.
        return paid + sum(
            max(paid - sustain.points(tick), 0) for tick in self._raises if tick < position
        )

    def sustain_points(self, position: float, *, inclusive: bool = True) -> int:
        """Points from all sustains up to a position."""
        index = bisect_right(self.ticks, position) - 1
        if index < 0:
            return 0
        return self._finished[index] + sum(
            self._value(sustain, position, inclusive=inclusive) for sustain in self._held[index]
        )

    def before_position(self, position: float) -> int:
        """Points paid before a position in the middle of the chart."""
        notes = self._note_totals[bisect_left(self.ticks, position)]
        return notes + self.sustain_points(position, inclusive=False)

    def before_note(self, index: int) -> int:
        """Points paid before a note, including sustains that end on it."""
        return self._note_totals[index] + self.sustain_points(self.ticks[index])

    def through(self, notes: int, position: float) -> int:
        """Points from so many notes, and from sustains up to a position."""
        return self._note_totals[notes] + self.sustain_points(position)

    def sustain_positions(self, most: int) -> list[float]:
        """List where sustain points are paid, thinned out to a sensible number."""
        sustains = [sustain for group in self._sustains_at for sustain in group]
        stride = 1 + sum(sustain.total for sustain in sustains) // most
        return sorted({p for sustain in sustains for p in sustain.positions(stride)})


def _lane_lengths(notes: list[FretNote]) -> list[list[int]]:
    """Get the length of each lane, joining a lane that is played while still held."""
    result = []
    previous: dict[Fret | GHLFret, tuple[list[int], int, int]] = {}
    for note in notes:
        lengths = [length for _, length in note.lanes]
        result.append(lengths)
        for index, (lane, _) in enumerate(note.lanes):
            if lane in previous:
                earlier, slot, start = previous[lane]
                overlap = start + earlier[slot] - note.tick
                if overlap > 0:
                    lengths[index] = max(lengths[index], overlap)
                    earlier[slot] = note.tick - start
            previous[lane] = (lengths, index, note.tick)
    return result
