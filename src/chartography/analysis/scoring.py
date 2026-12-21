"""Scores that do not depend on star power."""

from __future__ import annotations

from chartography.analysis.rules import CLONE_HERO, ScoringRules
from chartography.model import AnyTrack, TempoMap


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
        58250
    """
    raise NotImplementedError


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
        256300
    """
    raise NotImplementedError
