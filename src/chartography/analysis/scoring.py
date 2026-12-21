"""Scores that do not depend on star power."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast

from chartography.analysis._drum_score import score_drums
from chartography.analysis._fret_score import FretScore
from chartography.analysis.rules import CLONE_HERO, ScoringRules
from chartography.model import (
    AnyTrack,
    DrumFlag,
    DrumNote,
    FretNote,
    Instrument,
    PhraseKind,
    TempoMap,
    Track,
)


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


@dataclass(frozen=True, slots=True)
class SoloBonus:
    """The bonus for hitting every note of one solo.

    Attributes:
        start_tick: Start of the solo.
        last_tick: Its last note, where the game awards the bonus.
        notes: Notes counted, with chords counted once on fretted instruments
            and every pad counted on drums.
        points: The bonus.

    Example:
        >>> SoloBonus(start_tick=768, last_tick=1536, notes=12, points=1200).points
        1200
    """

    start_tick: int
    last_tick: int
    notes: int
    points: int


def solo_bonuses(
    track: AnyTrack,
    *,
    rules: ScoringRules = CLONE_HERO,
    double_kick: bool = True,
) -> list[SoloBonus]:
    """Work out the bonus for each solo, when every note in it is hit.

    Solos that overlap count as one, as in Clone Hero. A solo with no notes
    earns nothing and is left out.

    Args:
        track: Track to score.
        rules: Scoring rules to use.
        double_kick: Whether double kick notes are played, and so count.

    Returns:
        The solos in tick order.

    Example:
        >>> sum(solo.points for solo in solo_bonuses(track))  # doctest: +SKIP
        4600
    """
    spans: list[list[int]] = []
    for phrase in sorted(track.phrases, key=lambda item: item.tick):
        if phrase.kind is not PhraseKind.SOLO:
            continue
        if spans and phrase.tick < spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], phrase.end)
        else:
            spans.append([phrase.tick, phrase.end])
    drums = track.key.instrument is Instrument.DRUMS
    found = []
    for start, end in spans:
        inside = track.between(start, end)
        if drums:
            notes = sum(
                1
                for note in cast(Sequence[DrumNote], inside)
                for _, _, flags in note.pads
                if double_kick or DrumFlag.DOUBLE_KICK not in flags
            )
        else:
            notes = len(inside)
        if notes:
            found.append(SoloBonus(start, inside[-1].tick, notes, notes * rules.solo_note_points))
    return found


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
