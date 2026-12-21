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
        name: Name of the game.
        note_points: Points for each fretted note in a chord at 1x.
        note_bonus: Points for each fretted note that nothing multiplies. A
            chord with uneven sustains earns it for every lane. It does not
            count towards the average multiplier. CHOpt calls it the clean play
            bonus.
        sustain_points_per_beat: Points for each beat held at 1x. A chord held
            for one beat earns this once, not once per note.
        whole_sustain_steps: Whether the gap between sustain points is rounded
            down to whole ticks, which makes sustains worth slightly more.
        drum_points: Points for each drum hit outside pro drums.
        pro_tom_points: Points for each tom or kick on pro drums.
        pro_cymbal_points: Points for each cymbal on pro drums.
        five_lane_cymbals: Whether yellow and orange on a 5-lane kit are worth
            the same as pro cymbals, as CHOpt has it for Clone Hero.
        dynamics_factor: What a correct ghost or accent multiplies the points
            of its hit by, before combo.
        dynamics_bonus: Points a correct ghost or accent adds to its hit,
            before combo.
        dynamics_in_base_score: Whether ghosts and accents also raise the base
            score that average multipliers are measured against.
        notes_per_multiplier: Notes in a row needed for each multiplier step. A
            fretted chord counts once, but every pad in a drum chord counts.
        max_multiplier: Highest multiplier without star power.
        bass_max_multiplier: The same, for 5-fret and 6-fret bass. Clone Hero
            stops at 4x as on guitar, but YARG goes up to 6x.
        star_power_factor: What star power multiplies the multiplier by.
        phrase_gain: Part of the bar filled by a star power phrase.
        whammy_gain_per_beat: Part of the bar filled by a beat of whammy.
        activation_minimum: Part of the bar needed to activate.
        full_bar_measures: Measures a full bar lasts.
        fill_delay_measures: Fewest measures between gaining enough star power
            to activate and the start of a drum fill, for that fill to appear.
        hit_window_seconds: How early or late a note can be hit.
        dynamic_drum_window: Whether drums use a window that depends on how
            close together the notes are, instead of ``hit_window_seconds``.
        star_cutoffs: Average multiplier needed for each number of stars. Empty
            if the game does not base stars on the average multiplier.
        solo_note_points: Bonus for each note of a solo, when every note in it
            is hit. A fretted chord is one note, and on drums every pad is one,
            kicks included. Nothing multiplies it, and it does not count towards
            the average multiplier.

    Example:
        >>> from dataclasses import replace
        >>> replace(CLONE_HERO, max_multiplier=6).max_multiplier
        6
    """

    name: str = "Clone Hero"
    note_points: int = 50
    note_bonus: int = 2
    sustain_points_per_beat: int = 25
    whole_sustain_steps: bool = True
    drum_points: int = 50
    pro_tom_points: int = 50
    pro_cymbal_points: int = 65
    five_lane_cymbals: bool = True
    dynamics_factor: int = 2
    dynamics_bonus: int = 0
    dynamics_in_base_score: bool = True
    notes_per_multiplier: int = 10
    max_multiplier: int = 4
    bass_max_multiplier: int = 4
    star_power_factor: int = 2
    phrase_gain: float = 1 / 4
    whammy_gain_per_beat: float = 1 / 30
    activation_minimum: float = 1 / 2
    full_bar_measures: float = 8.0
    fill_delay_measures: float = 1.0
    hit_window_seconds: float = 0.07
    dynamic_drum_window: bool = True
    star_cutoffs: Mapping[int, float] = field(
        default_factory=lambda: MappingProxyType({3: 1.0, 4: 2.0, 5: 2.8, 6: 3.6, 7: 4.4})
    )
    solo_note_points: int = 100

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

    def drum_hit_window(self, before: float, after: float) -> float:
        """Work out how early or late a drum note can be hit.

        Clone Hero's window shrinks from 86 to 48 milliseconds as notes get
        closer together. The numbers are the ones CHOpt uses.

        Args:
            before: Seconds since the previous note.
            after: Seconds until the next note.

        Returns:
            The window on each side of the note, in seconds.

        Example:
            >>> round(CLONE_HERO.drum_hit_window(before=1.0, after=0.05), 3)
            0.077
        """
        if not self.dynamic_drum_window:
            return self.hit_window_seconds
        gap = sum(min(max(side, 0.0375), 0.085) for side in (before, after))
        return -2.23425815 * gap**2 + 0.9428571428571415 * gap - 0.01


CLONE_HERO: Final = ScoringRules()
"""Clone Hero rules.

The pro drum points, dynamics and combo rules reproduce a real in-game score
exactly: 392,130 for a full combo of "Portraits - Glitch" on Expert pro drums
with double kicks and every dynamic hit, without using star power. The game
showed an average multiplier of 3.963x for it. That matches a base score of
98,930, with 3.9637 cut to three decimals instead of rounded.

The rules have also been checked against the parts of hundreds of full combos on
Clone Hero's leaderboards, on 33 guitar and bass charts and 16 drum charts. Notes,
sustains, combo, base scores and the clean play bonus (``note_bonus``) agree.
Nobody has gained more star power than the best path allows, and on several
charts the best players gain exactly as much.

The solo bonus of 100 points a note is as CHOpt and its SightRead library have it,
with chords counted once on fretted instruments and every pad counted on drums.

``fill_delay_measures`` comes from those scores too. CHOpt uses 2 seconds, which
is the same at 120 BPM in 4/4. But players have used fills 1.56 seconds after a
phrase at a fast tempo (1.13 measures), and none have used some that were 1.69
seconds after one at a slow tempo (0.56 measures).
"""

YARG: Final = ScoringRules(
    name="YARG",
    note_bonus=0,
    whole_sustain_steps=False,
    pro_tom_points=60,
    pro_cymbal_points=60,
    five_lane_cymbals=False,
    dynamics_factor=1,
    dynamics_bonus=25,
    dynamics_in_base_score=False,
    bass_max_multiplier=6,
    dynamic_drum_window=False,
    fill_delay_measures=0.0,  # Its engine only checks the bar at the activation note.
    star_cutoffs=MappingProxyType({}),
)
"""YARG rules, from its source code. Not checked against in-game scores.

Its solo bonus is also 100 points a note when the whole solo is hit, falling to
nothing at 60% of the notes. Only a full combo is scored here.

There are no star cutoffs, because YARG compares scores with a base score that
already includes combo, using different cutoffs for each instrument.
"""
