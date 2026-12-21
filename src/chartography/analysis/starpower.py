"""Optimal star power paths and average multipliers.

The average multiplier is a score divided by the base score, with solo bonuses
left out of both. This is the definition Clone Hero uses for stars.

Fretted instruments can activate star power anywhere. Drums can only do so by
hitting the activation note at the end of a drum fill. Leaving that one pad
unhit skips the fill, keeps the combo and still earns the points for the note.
A drum path is therefore a choice to take or skip each fill that appears.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from chartography.analysis.rules import CLONE_HERO, ScoringRules
from chartography.model import (
    AnyTrack,
    Difficulty,
    DrumNote,
    DrumPad,
    Instrument,
    Song,
    TempoMap,
    Track,
)


@dataclass(frozen=True, slots=True)
class PathSettings:
    """How well the player is assumed to play.

    Numbers run from 0 to 1, where 1 is perfect.

    Attributes:
        squeeze: How much of the hit window is used to fit notes into an
            activation.
        early_whammy: How much of the hit window is used to start whammying
            sustains early.
        whammy: How much of each star power sustain is whammied.
        dynamics: Whether ghosts and accents are hit with the right strength.
            Turn this off for drum kits that do not report strength.
        double_kick: Whether double kick notes are played.

    Raises:
        ValueError: If a number is outside 0 to 1.

    Example:
        >>> PathSettings(squeeze=0.5).whammy
        1.0
    """

    squeeze: float = 1.0
    early_whammy: float = 1.0
    whammy: float = 1.0
    dynamics: bool = True
    double_kick: bool = True

    def __post_init__(self) -> None:
        """Reject values outside 0 to 1."""
        for name in ("squeeze", "early_whammy", "whammy"):
            value = getattr(self, name)
            if not 0 <= value <= 1:
                raise ValueError(f"{name} must be between 0 and 1, got {value}")


PERFECT: Final = PathSettings()
"""Settings for a player who squeezes and whammies perfectly."""


_PADS_LEFT_TO_RIGHT: Final = (
    DrumPad.KICK,  # Only used when no pad is hit with it.
    DrumPad.RED,
    DrumPad.YELLOW,
    DrumPad.BLUE,
    DrumPad.ORANGE,
    DrumPad.GREEN,
)


def activation_pad(note: DrumNote) -> DrumPad:
    """Find the one pad in a drum chord that activates star power.

    It is the rightmost pad. A kick is only used if nothing else is hit.

    Args:
        note: The note at the end of a drum fill.

    Returns:
        The pad to hit to activate, or to leave unhit to skip.

    Raises:
        ValueError: If the note has no pads.

    Example:
        >>> from chartography.model import DrumFlag
        >>> kick = (DrumPad.KICK, 0, DrumFlag.NONE)
        >>> cymbal = (DrumPad.GREEN, 0, DrumFlag.CYMBAL)
        >>> activation_pad(DrumNote(768, (kick, cymbal)))
        <DrumPad.GREEN: 'green'>
    """
    if not note.pads:
        raise ValueError("note has no pads")
    return max((pad for pad, _, _ in note.pads), key=_PADS_LEFT_TO_RIGHT.index)


@dataclass(frozen=True, slots=True)
class DrumFill:
    """A chance to activate star power on drums.

    Attributes:
        start_tick: Start of the fill. This decides whether it appears.
        activation_tick: Position of the activation note.
        pad: Pad that activates star power.
        generated: Whether the fill was made up because the chart has none.

    Example:
        >>> DrumFill(start_tick=14592, activation_tick=15360, pad=DrumPad.GREEN).generated
        False
    """

    start_tick: int
    activation_tick: int
    pad: DrumPad
    generated: bool = False


@dataclass(frozen=True, slots=True)
class Activation:
    """One use of star power.

    Attributes:
        start_tick: Where star power is activated.
        end_tick: Where it runs out.
        phrases: Phrases collected since the previous activation ended.
        overlapped: Phrases collected while this activation is running.
        gain: Extra points earned.
        skipped_fills: Drum fills that appear before this one and are skipped.
            ``None`` for fretted instruments.
        needs_early_hit: Whether the drum fill only appears if the last note of
            a star power phrase is hit early.

    Example:
        >>> Activation(start_tick=7680, end_tick=10752, phrases=2, overlapped=1, gain=9400).gain
        9400
    """

    start_tick: int
    end_tick: int
    phrases: int
    overlapped: int = 0
    gain: int = 0
    skipped_fills: int | None = None
    needs_early_hit: bool = False


@dataclass(frozen=True, slots=True)
class StarPowerPath:
    """A plan for when to use star power.

    Attributes:
        activations: Activations in order.
        score: Total score for the path, without solo bonuses.
        unused_phrases: Phrases collected after the last activation.

    Example:
        >>> first = Activation(7680, 10752, phrases=2)
        >>> second = Activation(20736, 25344, phrases=2, overlapped=1)
        >>> StarPowerPath((first, second), score=250_000, unused_phrases=1).notation
        '2-2(+1)-ES1'
    """

    activations: tuple[Activation, ...] = ()
    score: int = 0
    unused_phrases: int = 0

    @property
    def notation(self) -> str:
        """The path in the short form used by players and by CHOpt.

        For fretted instruments, each number is the phrases collected before an
        activation. ``(+1)`` is a phrase collected during it, and ``ES1`` is a
        phrase left unused.

        For drums, each number is the fills to skip before activating. ``(E)``
        means a phrase must be finished early for the fill to appear.

        Returns:
            The notation, or an empty string if there is nothing to show.

        Example:
            >>> StarPowerPath((Activation(0, 768, phrases=3),)).notation
            '3'
            >>> take_first = Activation(0, 768, phrases=2, skipped_fills=0)
            >>> skip_two = Activation(3072, 3840, phrases=3, skipped_fills=2)
            >>> StarPowerPath((take_first, skip_two), unused_phrases=1).notation
            '0-2'
        """
        parts = []
        for item in self.activations:
            if item.skipped_fills is not None:
                parts.append(f"{item.skipped_fills}{'(E)' if item.needs_early_hit else ''}")
            else:
                overlap = f"(+{item.overlapped})" if item.overlapped else ""
                parts.append(f"{item.phrases}{overlap}")
        on_drums = any(item.skipped_fills is not None for item in self.activations)
        if self.unused_phrases and not on_drums:
            parts.append(f"ES{self.unused_phrases}")
        return "-".join(parts)


@dataclass(frozen=True, slots=True)
class MultiplierResult:
    """Average multipliers for a track, with the scores behind them.

    Attributes:
        base_score: Every note and sustain at 1x.
        score_without_sp: Full combo score without using star power.
        optimal_score: Full combo score on the best star power path.

    Example:
        >>> result = MultiplierResult(50_000, 195_000, 260_000)
        >>> result.average, result.average_without_sp
        (5.2, 3.9)
    """

    base_score: int
    score_without_sp: int
    optimal_score: int

    @property
    def average(self) -> float | None:
        """Average multiplier on the best star power path.

        Returns:
            The multiplier, or ``None`` if the track has no notes.

        Example:
            >>> MultiplierResult(1_000, 3_500, 4_400).average
            4.4
        """
        return self.optimal_score / self.base_score if self.base_score else None

    @property
    def average_without_sp(self) -> float | None:
        """Average multiplier when star power is never used.

        Returns:
            The multiplier, or ``None`` if the track has no notes.

        Example:
            >>> MultiplierResult(0, 0, 0).average_without_sp is None
            True
        """
        return self.score_without_sp / self.base_score if self.base_score else None


def drum_fills(track: Track[DrumNote], tempo_map: TempoMap) -> list[DrumFill]:
    """List every chance to activate star power on a drum track.

    Which of these appear in a run depends on the star power held at the time,
    so ``optimize`` decides that. Fills are generated if the chart has none.

    Args:
        track: Drum track to search.
        tempo_map: Timing for the song.

    Returns:
        Fills in tick order.

    Example:
        >>> drum_fills(track, song.tempo_map)[0].pad  # doctest: +SKIP
        <DrumPad.GREEN: 'green'>
    """
    raise NotImplementedError


def optimize(
    track: AnyTrack,
    tempo_map: TempoMap,
    *,
    rules: ScoringRules = CLONE_HERO,
    settings: PathSettings = PERFECT,
) -> StarPowerPath:
    """Find the star power path with the highest score.

    Assumes every note is hit, apart from drum activation notes that are left
    out to skip a fill. On drums, star power is only activated at fills.

    Args:
        track: Track to optimise.
        tempo_map: Timing for the song.
        rules: Scoring rules to use.
        settings: How well the player squeezes and whammies.

    Returns:
        The best path. It has no activations if star power is never available.

    Example:
        >>> path = optimize(track, song.tempo_map)  # doctest: +SKIP
        >>> path.notation  # doctest: +SKIP
        '2-2(+1)-3'
    """
    raise NotImplementedError


def average_multiplier(
    track: AnyTrack,
    tempo_map: TempoMap,
    *,
    rules: ScoringRules = CLONE_HERO,
    settings: PathSettings = PERFECT,
) -> MultiplierResult:
    """Calculate the average multiplier of one track.

    Args:
        track: Track to score.
        tempo_map: Timing for the song.
        rules: Scoring rules to use.
        settings: How well the player squeezes and whammies.

    Returns:
        Average multipliers with and without star power.

    Example:
        >>> result = average_multiplier(track, song.tempo_map)  # doctest: +SKIP
        >>> f"{result.average:.3f}x"  # doctest: +SKIP
        '4.812x'
    """
    raise NotImplementedError


def average_multipliers(
    song: Song,
    *,
    difficulty: Difficulty = Difficulty.EXPERT,
    rules: ScoringRules = CLONE_HERO,
    settings: PathSettings = PERFECT,
) -> dict[Instrument, MultiplierResult]:
    """Calculate the average multiplier of every instrument in a song.

    Vocals are left out because they are not scored this way.

    Args:
        song: Song to score.
        difficulty: Difficulty to use for every instrument.
        rules: Scoring rules to use.
        settings: How well the player squeezes and whammies.

    Returns:
        A result for each instrument charted at that difficulty.

    Example:
        >>> for instrument, result in average_multipliers(song).items():  # doctest: +SKIP
        ...     print(instrument.name, result.average)
        GUITAR 4.812
        DRUMS 4.655
    """
    raise NotImplementedError
