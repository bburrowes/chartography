"""Scoring rules, kept as data so that games can be swapped."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Final

from chartography.model import DrumFlag


@dataclass(frozen=True)
class ScoringRules:
    """Numbers that decide scores and star power in a game.

    The defaults are Clone Hero's rules.

    Attributes:
        note_points: Points for each fretted note in a chord at 1x.
        sustain_points_per_beat: Points for each beat held at 1x. A chord held
            for one beat earns this once, not once per note.
        drum_points: Points for each drum hit outside pro drums.
        pro_tom_points: Points for each tom or kick on pro drums.
        pro_cymbal_points: Points for each cymbal on pro drums.
        dynamics_factor: What a correct ghost or accent multiplies the points
            of its hit by, before combo.
        dynamics_bonus: Points a correct ghost or accent adds to its hit,
            before combo.
        notes_per_multiplier: Notes in a row needed for each multiplier step. A
            fretted chord counts once, but every pad in a drum chord counts.
        max_multiplier: Highest multiplier without star power.
        bass_max_multiplier: The same, for bass.
        star_power_factor: What star power multiplies the multiplier by.
        phrase_gain: Part of the bar filled by a star power phrase.
        whammy_gain_per_beat: Part of the bar filled by a beat of whammy.
        activation_minimum: Part of the bar needed to activate.
        full_bar_measures: Measures a full bar lasts.
        fill_delay_seconds: Shortest time between gaining enough star power to
            activate and the start of a drum fill, for that fill to appear.
        hit_window_seconds: How early or late a fretted note can be hit.
        star_cutoffs: Average multiplier needed for each number of stars. Empty
            if the game does not base stars on the average multiplier.

    Example:
        >>> from dataclasses import replace
        >>> replace(CLONE_HERO, max_multiplier=6).max_multiplier
        6
    """

    note_points: int = 50
    sustain_points_per_beat: int = 25
    drum_points: int = 50
    pro_tom_points: int = 50
    pro_cymbal_points: int = 65
    dynamics_factor: int = 2
    dynamics_bonus: int = 0
    notes_per_multiplier: int = 10
    max_multiplier: int = 4
    bass_max_multiplier: int = 4
    star_power_factor: int = 2
    phrase_gain: float = 1 / 4
    whammy_gain_per_beat: float = 1 / 30
    activation_minimum: float = 1 / 2
    full_bar_measures: float = 8.0
    fill_delay_seconds: float = 2.0
    hit_window_seconds: float = 0.07
    star_cutoffs: Mapping[int, float] = field(
        default_factory=lambda: MappingProxyType({3: 1.0, 4: 2.0, 5: 2.8, 6: 3.6, 7: 4.4})
    )

    def points_for_drum(self, flags: DrumFlag, *, pro: bool, dynamics: bool = True) -> int:
        """Score one pad hit at a 1x multiplier.

        Args:
            flags: Modifiers on the hit.
            pro: Whether it is played on pro drums, where cymbals are separate.
            dynamics: Whether a ghost or accent is hit with the right strength.

        Returns:
            Points before combo and star power.

        Example:
            >>> from chartography.model import DrumFlag
            >>> CLONE_HERO.points_for_drum(DrumFlag.CYMBAL | DrumFlag.ACCENT, pro=True)
            130
            >>> YARG.points_for_drum(DrumFlag.GHOST, pro=True)
            85
        """
        points = self.drum_points
        if pro:
            points = self.pro_cymbal_points if DrumFlag.CYMBAL in flags else self.pro_tom_points
        if dynamics and flags & (DrumFlag.GHOST | DrumFlag.ACCENT):
            points = points * self.dynamics_factor + self.dynamics_bonus
        return points


CLONE_HERO: Final = ScoringRules()
"""Clone Hero rules.

The pro drum points, dynamics and combo rules reproduce a real in-game score
exactly: 392,130 for a full combo of "Portraits - Glitch" on Expert pro drums
with double kicks and every dynamic hit, without using star power. The game
showed an average multiplier of 3.963x for it. That matches a base score of
98,930, with 3.9637 cut to three decimals instead of rounded.
"""

YARG: Final = ScoringRules(
    pro_tom_points=60,
    pro_cymbal_points=60,
    dynamics_factor=1,
    dynamics_bonus=25,
    bass_max_multiplier=6,
    fill_delay_seconds=0.0,  # Its engine only checks the bar at the activation note.
    star_cutoffs=MappingProxyType({}),
)
"""YARG rules, from its source code. Not checked against in-game scores.

There are no star cutoffs, because YARG compares scores with a base score that
already includes combo, using different cutoffs for each instrument.
"""
