"""Search for the best star power path on fretted instruments.

Star power can be activated anywhere, so the search considers activating just
before every note and every sustain point. An activation always empties the bar.
What carries over is which phrases are still to come, and how much of the
whammy has gone by. Those two make up a state, and the best continuation from
each state is worked out once.

Positions are ticks, and can fall between two whole ticks.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final

from chartography.analysis._fret_score import JUST_AFTER, FretScore
from chartography.analysis.rules import ScoringRules
from chartography.model import FretNote, Phrase, TempoMap

_EPSILON: Final = 1e-9
_MOST_SUSTAIN_CANDIDATES: Final = 20_000


@dataclass(frozen=True, slots=True)
class Step:
    """One activation on a path."""

    start: float
    end: float
    phrases: int  # Counted from the start of the song until the path is known.
    overlapped: int
    gain: int


_State = tuple[int, float]  # Next phrase, and total whammy that has gone by.
_Best = tuple[int, Step | None, _State]
# An activation, the state it leads to, and a state at least as good as that one.
_Option = tuple[Step, _State, _State]


class _Gauge:
    """How the star power bar fills and drains along the chart."""

    def __init__(
        self,
        whammy: Sequence[tuple[float, float]],
        gain: float,
        tempo_map: TempoMap,
        rules: ScoringRules,
    ) -> None:
        self.starts = [start for start, _ in whammy]
        self._ends = [end for _, end in whammy]
        cuts = {0.0, *(float(item.tick) for item in tempo_map.time_signatures)}
        cuts.update(edge for span in whammy for edge in span)
        self._cuts = sorted(cuts)
        self._drains = []
        self._gains = []
        self._gained = [0.0]
        inside = 0
        for index, cut in enumerate(self._cuts):
            one_tick = tempo_map.tick_to_measure(cut + 1) - tempo_map.tick_to_measure(cut)
            self._drains.append(one_tick / rules.full_bar_measures)
            while inside < len(whammy) and whammy[inside][1] <= cut:
                inside += 1
            held = inside < len(whammy) and whammy[inside][0] <= cut
            self._gains.append(gain if held else 0.0)
            if index + 1 < len(self._cuts):
                length = self._cuts[index + 1] - cut
                self._gained.append(self._gained[-1] + self._gains[-1] * length)

    def whammied(self, position: float) -> float:
        """Total star power whammied by a position, as if the bar had no limit."""
        index = max(bisect_right(self._cuts, position) - 1, 0)
        return self._gained[index] + self._gains[index] * max(position - self._cuts[index], 0)

    def span_start(self, position: float) -> float:
        """Start of the whammy that a position is inside, or the position itself."""
        index = bisect_right(self.starts, position) - 1
        if index >= 0 and position < self._ends[index]:
            return self.starts[index]
        return position

    def run(
        self, position: float, bar: float, until: float, *, whammy: bool = True
    ) -> tuple[float, float]:
        """Drain the bar, and return where it stopped and what was left.

        It stops at ``until``, or earlier if the bar runs out.
        """
        index = max(bisect_right(self._cuts, position) - 1, 0)
        while position < until:
            end = until
            if index + 1 < len(self._cuts):
                end = min(end, self._cuts[index + 1])
            rate = (self._gains[index] if whammy else 0.0) - self._drains[index]
            if rate < 0 and bar + rate * (end - position) < -_EPSILON:
                return position + bar / -rate, 0.0
            bar = min(max(bar + rate * (end - position), 0.0), 1.0)
            position = end
            index += 1
        return position, bar


class FretPathFinder:
    """Finds the best path through one fretted track."""

    def __init__(
        self,
        notes: Sequence[FretNote],
        score: FretScore,
        phrases: Sequence[Phrase],
        tempo_map: TempoMap,
        rules: ScoringRules,
        *,
        squeeze: float,
        early_whammy: float,
        whammy: float,
    ) -> None:
        self._rules = rules
        self._score = score
        self._ticks = score.ticks

        def shifted(tick: int, seconds: float) -> float:
            if not seconds:
                return float(tick)
            return tempo_map.seconds_to_tick(tempo_map.tick_to_seconds(tick) + seconds)

        window = rules.hit_window_seconds
        self._early = [shifted(tick, -window * squeeze) for tick in self._ticks]
        self._late = [shifted(tick, window * squeeze) for tick in self._ticks]
        # For each note, the earliest that it or any later note can be hit.
        self._reach = list(self._early)
        for index in range(len(self._reach) - 2, -1, -1):
            self._reach[index] = min(self._reach[index], self._reach[index + 1])

        spans = []
        ends = set()
        for phrase in phrases:
            first = bisect_left(self._ticks, phrase.tick)
            last = bisect_left(self._ticks, phrase.end) - 1
            if last < first:
                continue
            ends.add(last)
            for note in notes[first : last + 1]:
                if length := max(length for _, length in note.lanes):
                    start = shifted(note.tick, -window * early_whammy)
                    spans.append((max(start, 0.0), float(note.tick + length)))
        self._phrase_notes = sorted(ends)
        gain = whammy * rules.whammy_gain_per_beat / tempo_map.resolution
        self._gauge = _Gauge(_merge(spans), gain, tempo_map, rules)

        # Everywhere star power could be activated: position and next note.
        marks = [(float(tick), index, True) for index, tick in enumerate(self._ticks)]
        marks += (
            (position, bisect_right(self._ticks, position), False)
            for position in score.sustain_positions(_MOST_SUSTAIN_CANDIDATES)
        )
        # A sustain point on the same tick as a note is paid before the note.
        marks.sort(key=lambda mark: (mark[0], mark[2]))
        self._positions = [position for position, _, _ in marks]
        self._is_note = [is_note for _, _, is_note in marks]
        self._next_note = [
            index if is_note else bisect_left(self._ticks, position)
            for position, index, is_note in marks
        ]
        self._collected = [bisect_left(self._phrase_notes, note) for note in self._next_note]
        self._whammied = [self._gauge.whammied(position) for position in self._positions]
        self._best: dict[_State, _Best] = {}
        self._full: list[_Best] = []
        self._limits: dict[int, int] = {}

    @property
    def phrase_count(self) -> int:
        """Number of phrases that give star power."""
        return len(self._phrase_notes)

    def best(self) -> tuple[list[Step], int]:
        """Find the best path, and how many phrases it leaves unused."""
        nothing: _Best = (0, None, (self.phrase_count, 0.0))
        # Best use of a full bar from each candidate onwards, last one first.
        self._full = [nothing] * (len(self._positions) + 1)
        for index in range(len(self._positions) - 1, -1, -1):
            best = self._full[index + 1]
            self._full[index] = self._improve(best, self._activate(index, 1.0, 1.0, index))

        path = []
        state: _State = (0, 0.0)
        while (chosen := self._solve(state))[1] is not None:
            assert chosen[1] is not None
            path.append(self._describe(chosen[1], state))
            state = chosen[2]
        return path, self.phrase_count - state[0]

    def _describe(self, step: Step, state: _State) -> Step:
        """Count phrases from the state that a step was really reached from."""
        return replace(step, phrases=step.phrases - state[0])

    def _improve(self, best: _Best, options: list[_Option]) -> _Best:
        """Replace the best choice if an option beats it.

        Star power that runs out during a long sustain can lead to thousands of
        slightly different states. Most are ruled out by a single state that has
        the whole sustain left, and so must be at least as good.
        """
        for step, following, bound in options:
            if step.gain + self._solve(bound)[0] <= best[0]:
                continue
            total = step.gain + self._solve(following)[0]
            if total > best[0]:
                best = (total, step, following)
        return best

    def _bar(self, state: _State, index: int) -> float:
        """Star power held just before a candidate."""
        phrases = max(self._collected[index] - state[0], 0) * self._rules.phrase_gain
        return min(phrases + max(self._whammied[index] - state[1], 0.0), 1.0)

    def _first(self, state: _State, bar: float) -> int:
        """First candidate at which there is enough star power."""
        return bisect_left(
            range(len(self._positions)), bar - _EPSILON, key=lambda index: self._bar(state, index)
        )

    def _limit(self, index: int) -> int:
        """Most that activating at a candidate can lead to, whatever the state.

        It supposes a full bar that could also have been kept as low as needed.
        """
        if index not in self._limits:
            nothing: _Best = (0, None, (self.phrase_count, 0.0))
            least = self._rules.activation_minimum
            self._limits[index] = self._improve(nothing, self._activate(index, 1.0, least, 0))[0]
        return self._limits[index]

    def _solve(self, state: _State) -> _Best:
        """Find the best continuation from a state."""
        if state in self._best:
            return self._best[state]
        ready = self._first(state, self._rules.activation_minimum)
        full = self._first(state, 1.0)
        best = self._full[full]
        for index in sorted(range(ready, full), key=self._limit, reverse=True):
            if self._limit(index) <= best[0]:
                break
            phrases = (self._collected[index] - state[0]) * self._rules.phrase_gain
            least = min(max(phrases, self._rules.activation_minimum), 1.0)
            options = self._activate(index, self._bar(state, index), least, ready)
            best = self._improve(best, options)
        self._best[state] = best
        return best

    def _activate(self, index: int, bar: float, least: float, ready: int) -> list[_Option]:
        """List the ways an activation just before a candidate can go.

        ``bar`` is the most star power there can be, and ``least`` the least
        that the player could have chosen to have.
        """
        gauge = self._gauge
        note = self._next_note[index]
        position = self._positions[index]
        latest = self._late[note] if self._is_note[index] else position
        soonest = position
        if index > ready:
            before = index - 1
            soonest = self._positions[before]
            if self._is_note[before]:
                soonest = max(self._early[self._next_note[before]], self._positions[ready])
            soonest = min(soonest, latest)
        paid = (
            self._score.before_note(note)
            if self._is_note[index]
            else self._score.before_position(position)
        )

        found: list[_Option] = []
        phrase = first_phrase = self._collected[index]

        def finish(end: float) -> None:
            found.append(self._finish(position, end, first_phrase, phrase, paid, note))

        # The soonest that star power can run out, by not whammying.
        gone, _ = gauge.run(soonest, least, float("inf"), whammy=False)
        at = latest
        while True:
            empty, _ = gauge.run(at, bar, float("inf"))
            last = self._phrase_notes[phrase] if phrase < self.phrase_count else None
            early = max(at, self._early[last]) if last is not None else float("inf")
            # Running out just as a whammy begins saves all of it for later.
            first = bisect_right(gauge.starts, max(gone, at))
            for start in gauge.starts[first : bisect_left(gauge.starts, min(empty, early))]:
                finish(start)
            if last is None or empty < early - _EPSILON:
                finish(empty)
                return found
            started = self._is_note[index] and last == note
            if not started and gone < self._late[last] - _EPSILON:
                # Finish the phrase late, so that star power has just run out.
                finish(min(empty, self._late[last]))
            # Hit the note as late as possible, so that less goes over a full bar.
            hit, left = gauge.run(at, bar, max(early, self._late[last]))
            at, bar = hit, min(left + self._rules.phrase_gain, 1.0)
            soon = self._early[last]
            _, spare = gauge.run(min(soon, gone), 1.0, gone, whammy=False)
            gone, _ = gauge.run(
                soon,
                min(1.0 - spare + self._rules.phrase_gain, 1.0),
                float("inf"),
                whammy=False,
            )
            phrase += 1

    def _finish(
        self, start: float, end: float, first_phrase: int, phrase: int, paid: int, note: int
    ) -> _Option:
        """Add up what an activation covers, given where it ends."""
        covered = bisect_right(self._reach, end + _EPSILON)
        # Include a short sustain that is paid just as star power runs out.
        position = end + 2 * JUST_AFTER
        if phrase < self.phrase_count:
            # A phrase that is saved for later must not be finished yet.
            saved = self._phrase_notes[phrase]
            covered = min(covered, saved)
            position = min(position, float(self._ticks[saved]))
        covered = max(covered, note)
        if covered > note:
            position = max(position, float(self._ticks[covered - 1]))
        points = self._score.through(covered, max(position, start)) - paid
        gain = max(points, 0) * (self._rules.star_power_factor - 1)
        step = Step(start, end, first_phrase, phrase - first_phrase, gain)
        # The bound must not reach back to before this activation.
        whole = max(self._gauge.span_start(end), min(start, end))
        return step, self._state(phrase, end), self._state(phrase, whole)

    def _state(self, phrase: int, position: float) -> _State:
        return phrase, round(self._gauge.whammied(position), 9)


def _merge(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Join spans that touch or overlap."""
    merged: list[tuple[float, float]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged
