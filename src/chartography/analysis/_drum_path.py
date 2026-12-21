"""Search for the best star power path on drums.

An activation always empties the bar, so the only thing that carries over from
one to the next is which star power phrases are still to come. That makes "the
best path from phrase N onwards" a small problem that can be solved from the
end of the song backwards.

Notes can be hit slightly early or late. For each activation, the search tracks
the earliest and latest point at which star power could run out. A phrase that
falls between the two can be finished during star power, which extends it, or
left until afterwards, which saves it for the next activation. Both are tried.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from itertools import accumulate
from typing import Final

from chartography.analysis._drum_score import ScoredChord
from chartography.analysis.rules import ScoringRules
from chartography.model import Phrase, TempoMap

_EPSILON: Final = 1e-9


@dataclass(frozen=True, slots=True)
class Step:
    """One activation on a path."""

    start_tick: int
    end_measure: float
    phrases: int
    overlapped: int
    gain: int
    skipped_fills: int
    needs_early_hit: bool


@dataclass(frozen=True, slots=True)
class _Outcome:
    """One way an activation can go."""

    end_measure: float
    next_phrase: int
    gain: int


class DrumPathFinder:
    """Finds the best path through one drum track.

    ``fills`` holds pairs of the first tick and the activation tick.
    """

    def __init__(
        self,
        chords: Sequence[ScoredChord],
        phrases: Sequence[Phrase],
        fills: Sequence[tuple[int, int]],
        tempo_map: TempoMap,
        rules: ScoringRules,
        squeeze: float,
    ) -> None:
        self._rules = rules
        self._fills = fills
        self._ticks = [chord.tick for chord in chords]
        self._seconds = [tempo_map.tick_to_seconds(tick) for tick in self._ticks]
        self._fill_measures = [tempo_map.tick_to_measure(start) for start, _ in fills]
        self._measures = [tempo_map.tick_to_measure(tick) for tick in self._ticks]
        self._totals = [0, *accumulate(chord.points for chord in chords)]

        windows = [squeeze * window for window in self._hit_windows()]

        def measure(seconds: float) -> float:
            return tempo_map.tick_to_measure(tempo_map.seconds_to_tick(seconds))

        # Where each chord falls, in measures, when hit early or late.
        self._early = [
            measure(at - by) if by else tempo_map.tick_to_measure(tick)
            for tick, at, by in zip(self._ticks, self._seconds, windows, strict=True)
        ]
        self._late = [
            measure(at + by) if by else tempo_map.tick_to_measure(tick)
            for tick, at, by in zip(self._ticks, self._seconds, windows, strict=True)
        ]
        self._phrase_chords = self._last_chords(phrases)
        self._outcomes = cache(self._find_outcomes)

    def _hit_windows(self) -> list[float]:
        gaps = [b - a for a, b in zip(self._seconds, self._seconds[1:], strict=False)]
        before = [float("inf"), *gaps]
        after = [*gaps, float("inf")]
        return [self._rules.drum_hit_window(a, b) for a, b in zip(before, after, strict=False)][
            : len(self._ticks)
        ]

    def _last_chords(self, phrases: Sequence[Phrase]) -> list[int]:
        """Find the chord that completes each phrase. Empty phrases give nothing."""
        chords = set()
        for phrase in phrases:
            last = bisect_left(self._ticks, phrase.end) - 1
            if last >= 0 and self._ticks[last] >= phrase.tick:
                chords.add(last)
        return sorted(chords)

    @property
    def phrase_count(self) -> int:
        """Number of phrases that give star power."""
        return len(self._phrase_chords)

    def best(self) -> tuple[list[Step], int]:
        """Find the best path, and how many phrases it leaves unused."""
        # Best gain, first step and following state for each starting phrase.
        count = self.phrase_count
        best: list[tuple[int, Step | None, int]] = [(0, None, count)] * (count + 1)
        for first in range(count - 1, -1, -1):
            for step, following in self._steps(first):
                total = step.gain + best[following][0]
                if total > best[first][0]:
                    best[first] = (total, step, following)

        path = []
        state = 0
        while (chosen := best[state][1]) is not None:
            path.append(chosen)
            state = best[state][2]
        return path, count - state

    def _steps(self, first: int) -> list[tuple[Step, int]]:
        """List every activation that can follow an empty bar at a phrase."""
        rules = self._rules
        needed = next(
            n
            for n in range(1, 1000)
            if n * rules.phrase_gain >= rules.activation_minimum - _EPSILON
        )
        if first + needed > self.phrase_count:
            return []
        ready = self._phrase_chords[first + needed - 1]
        on_time = self._measures[ready] + rules.fill_delay_measures - _EPSILON
        early = self._early[ready] + rules.fill_delay_measures - _EPSILON

        steps = []
        skipped = 0
        for index, (_, activation_tick) in enumerate(self._fills):
            chord = bisect_left(self._ticks, activation_tick)
            if chord <= ready or self._fill_measures[index] < early:
                continue
            collected = bisect_left(self._phrase_chords, chord) - first
            bar = min(1.0, collected * rules.phrase_gain)
            needs_early_hit = self._fill_measures[index] < on_time
            for outcome in self._outcomes(chord, bar):
                step = Step(
                    start_tick=activation_tick,
                    end_measure=outcome.end_measure,
                    phrases=collected,
                    overlapped=outcome.next_phrase - first - collected,
                    gain=outcome.gain,
                    skipped_fills=skipped,
                    needs_early_hit=needs_early_hit,
                )
                steps.append((step, outcome.next_phrase))
            skipped += not needs_early_hit
        return steps

    def _find_outcomes(self, chord: int, bar: float) -> list[_Outcome]:
        """List the ways an activation can go, starting from its first chord."""
        full = self._rules.full_bar_measures
        gained = self._rules.phrase_gain * full
        soonest = self._early[chord] + bar * full
        latest = self._late[chord] + bar * full

        outcomes = []
        phrase = bisect_left(self._phrase_chords, chord)
        while phrase < self.phrase_count:
            last = self._phrase_chords[phrase]
            if self._early[last] > latest + _EPSILON:
                break  # Star power runs out before this phrase can be finished.
            if self._late[last] > soonest + _EPSILON and last != chord:
                # Finish the phrase late, so that star power has just run out.
                outcomes.append(self._outcome(chord, min(latest, self._late[last]), phrase))
            soonest = max(soonest, self._early[last])
            soonest = min(soonest + gained, self._early[last] + full)
            latest = min(latest + gained, self._late[last] + full)
            phrase += 1
        outcomes.append(self._outcome(chord, latest, phrase))
        return outcomes

    def _outcome(self, chord: int, end: float, next_phrase: int) -> _Outcome:
        """Add up the chords that can be hit before star power runs out."""
        after = chord + 1
        # A phrase that is saved for later must not be hit during star power.
        limit = len(self._ticks)
        if next_phrase < self.phrase_count:
            limit = self._phrase_chords[next_phrase]
        while after < limit and self._early[after] <= end + _EPSILON:
            after += 1
        points = self._totals[after] - self._totals[chord]
        return _Outcome(end, next_phrase, points * (self._rules.star_power_factor - 1))
