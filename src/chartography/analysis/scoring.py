"""Scores that do not depend on star power."""

from __future__ import annotations

import math
from typing import cast

from chartography.analysis._drum_score import score_drums
from chartography.analysis._fret_score import FretScore
from chartography.analysis.rules import CLONE_HERO, ScoringRules
from chartography.model import AnyTrack, DrumNote, FretNote, Instrument, TempoMap, Track


def base_score(
    track: AnyTrack,
    tempo_map: TempoMap,
    *,
    rules: ScoringRules = CLONE_HERO,
    double_kick: bool = True,
) -> int:
    """Score every note and sustain at a 1x multiplier.

    This is what average multipliers and star cutoffs are measured against.
    Solo bonuses are not included. For Clone Hero, the extra points for drum
    dynamics are, so an average multiplier cannot pass 4x without star power.

    Args:
        track: Track to score.
        tempo_map: Timing for the song.
        rules: Scoring rules to use.
        double_kick: Whether to count double kick notes.

    Returns:
        The base score. Zero for an empty track.

    Example:
        >>> base_score(track, song.tempo_map)  # doctest: +SKIP
        98930
    """
    if track.key.instrument is not Instrument.DRUMS:
        return FretScore(cast(Track[FretNote], track), tempo_map.resolution, rules).unmultiplied
    chords = score_drums(
        cast(Track[DrumNote], track),
        rules,
        dynamics=rules.dynamics_in_base_score,
        double_kick=double_kick,
    )
    return sum(chord.unmultiplied for chord in chords)


def star_cutoffs(
    track: AnyTrack,
    tempo_map: TempoMap,
    *,
    rules: ScoringRules = CLONE_HERO,
    double_kick: bool = True,
) -> dict[int, int]:
    """Work out the score needed for each number of stars.

    Args:
        track: Track to score.
        tempo_map: Timing for the song.
        rules: Scoring rules to use.
        double_kick: Whether to count double kick notes.

    Returns:
        Lowest score, without solo bonuses, for each number of stars. Empty if
        the rules have no star cutoffs.

    Example:
        >>> star_cutoffs(track, song.tempo_map)[7]  # doctest: +SKIP
        435292
    """
    base = base_score(track, tempo_map, rules=rules, double_kick=double_kick)
    # Rounding first hides errors such as 2.8 * 5 being slightly above 14.
    return {
        stars: math.ceil(round(base * needed, 6)) for stars, needed in rules.star_cutoffs.items()
    }
