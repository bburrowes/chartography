"""Points for each drum chord in a full combo."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from chartography.analysis.rules import ScoringRules
from chartography.model import DrumFlag, DrumKit, DrumNote, DrumPad, Track

PADS_LEFT_TO_RIGHT: Final = (
    DrumPad.KICK,
    DrumPad.RED,
    DrumPad.YELLOW,
    DrumPad.BLUE,
    DrumPad.ORANGE,
    DrumPad.GREEN,
)


@dataclass(frozen=True, slots=True)
class ScoredChord:
    """Points for the pads hit at one tick."""

    tick: int
    unmultiplied: int
    points: int  # With the combo multiplier, but not star power.


def score_drums(
    track: Track[DrumNote], rules: ScoringRules, *, dynamics: bool, double_kick: bool
) -> list[ScoredChord]:
    """Score a full combo without star power, one chord at a time."""
    pro = track.drum_kit is DrumKit.FOUR_LANE_PRO or (
        track.drum_kit is DrumKit.FIVE_LANE and rules.five_lane_cymbals
    )
    chords = []
    combo = 0
    for note in track.notes:
        pads = [
            (PADS_LEFT_TO_RIGHT.index(pad), flags)
            for pad, _, flags in note.played
            if double_kick or DrumFlag.DOUBLE_KICK not in flags
        ]
        if not pads:
            continue
        unmultiplied = points = 0
        # Each pad raises the combo, so the order matters where it steps up.
        for _, flags in sorted(pads, key=lambda item: item[0]):
            combo += 1
            multiplier = min(combo // rules.notes_per_multiplier + 1, rules.max_multiplier)
            value = rules.points_for_drum(flags, pro=pro, dynamics=dynamics)
            unmultiplied += value
            points += value * multiplier
        chords.append(ScoredChord(note.tick, unmultiplied, points))
    return chords
