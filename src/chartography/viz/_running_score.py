"""The score at any point along a star power path."""

from __future__ import annotations

from bisect import bisect_left
from itertools import accumulate
from typing import cast

from chartography.analysis._drum_score import score_drums
from chartography.analysis._fret_score import FretScore
from chartography.analysis.rules import ScoringRules
from chartography.analysis.scoring import base_score, solo_bonuses
from chartography.analysis.starpower import PathSettings, StarPowerPath
from chartography.model import AnyTrack, DrumNote, FretNote, Instrument, TempoMap, Track


class RunningScore:
    """Scores just before each tick, including star power and solo bonuses.

    A solo's bonus is counted from just after its last note, where games award it.
    """

    def __init__(
        self,
        track: AnyTrack,
        tempo_map: TempoMap,
        path: StarPowerPath,
        rules: ScoringRules,
        settings: PathSettings,
    ) -> None:
        self._path = path
        self._factor = rules.star_power_factor
        self.base = base_score(track, tempo_map, rules=rules, double_kick=settings.double_kick)
        solos = solo_bonuses(track, rules=rules, double_kick=settings.double_kick)
        self._solo_ticks = [solo.last_tick for solo in solos]
        self._solo_totals = [0, *accumulate(solo.points for solo in solos)]
        self._frets: FretScore | None = None
        self._bonus = [0]
        if track.key.instrument is Instrument.DRUMS:
            chords = score_drums(
                cast(Track[DrumNote], track),
                rules,
                dynamics=settings.dynamics,
                double_kick=settings.double_kick,
            )
            self._ticks = [chord.tick for chord in chords]
            self._totals = [0, *accumulate(chord.points for chord in chords)]
        else:
            self._frets = FretScore(cast(Track[FretNote], track), tempo_map.resolution, rules)
            self._ticks = self._frets.ticks
            self._bonus = [0, *accumulate(self._frets.bonuses)]

    def _points(self, tick: int) -> int:
        """Points that star power can double."""
        if self._frets is not None:
            return self._frets.before_position(tick)
        return self._totals[bisect_left(self._ticks, tick)]

    def before(self, tick: int) -> int:
        """Score just before a tick."""
        plain = self._points(tick)
        total = plain
        if self._frets is not None:
            total += self._bonus[bisect_left(self._ticks, tick)]
        total += self._solo_totals[bisect_left(self._solo_ticks, tick)]
        for item in self._path.activations:
            if tick > item.end_tick:
                total += item.gain
            elif tick > item.start_tick:
                # The exact gain is known at the end, so never go over it.
                earned = (plain - self._points(item.start_tick)) * (self._factor - 1)
                total += min(earned, item.gain)
        return total
