"""Optimal star power paths and average multipliers.

The average multiplier is a score divided by the base score, with solo bonuses
left out of both. This is the definition Clone Hero uses for stars.

Fretted instruments can activate star power anywhere. Drums can only do so by
hitting the activation note at the end of a drum fill. Leaving that one pad
unhit skips the fill, keeps the combo and still earns the points for the note.
A drum path is therefore a choice to take or skip each fill that appears.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Final, cast

from chartography.analysis._drum_path import DrumPathFinder
from chartography.analysis._drum_score import PADS_LEFT_TO_RIGHT, score_drums
from chartography.analysis._fret_path import FretPathFinder
from chartography.analysis._fret_score import FretScore
from chartography.analysis.rules import CLONE_HERO, ScoringRules
from chartography.analysis.scoring import base_score, solo_bonuses
from chartography.model import (
    AnyTrack,
    Difficulty,
    DrumNote,
    DrumPad,
    FretNote,
    Instrument,
    Phrase,
    PhraseKind,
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
    # Kick comes first in the list, so any other pad is chosen over it.
    return max((pad for pad, _, _ in note.played), key=PADS_LEFT_TO_RIGHT.index)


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
        score: Score for the path without solo bonuses, which is what average
            multipliers are measured with.
        unused_phrases: Phrases collected after the last activation.
        note_bonus: Part of the score that does not count towards the average
            multiplier.
        solo_bonus: Bonus for hitting every note of every solo.

    Example:
        >>> first = Activation(7680, 10752, phrases=2)
        >>> second = Activation(20736, 25344, phrases=2, overlapped=1)
        >>> StarPowerPath((first, second), score=250_000, unused_phrases=1).notation
        '2-2(+1)-ES1'
    """

    activations: tuple[Activation, ...] = ()
    score: int = 0
    unused_phrases: int = 0
    note_bonus: int = 0
    solo_bonus: int = 0

    @property
    def total_score(self) -> int:
        """The highest score possible, solo bonuses included.

        Returns:
            ``score`` and ``solo_bonus`` together.

        Example:
            >>> StarPowerPath(score=250_000, solo_bonus=4_600).total_score
            254600
        """
        return self.score + self.solo_bonus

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

    Clone Hero cuts averages to three decimals, so it shows 3.9637 as 3.963.

    Attributes:
        base_score: Every note and sustain at 1x.
        score_without_sp: Full combo score without using star power.
        optimal_score: Full combo score on the best star power path.
        note_bonus: Part of both scores that does not count towards averages.

    Example:
        >>> result = MultiplierResult(50_000, 195_000, 260_000)
        >>> result.average, result.average_without_sp
        (5.2, 3.9)
    """

    base_score: int
    score_without_sp: int
    optimal_score: int
    note_bonus: int = 0

    @property
    def average(self) -> float | None:
        """Average multiplier on the best star power path.

        Returns:
            The multiplier, or ``None`` if the track has no notes.

        Example:
            >>> MultiplierResult(1_000, 3_500, 4_400).average
            4.4
        """
        if not self.base_score:
            return None
        return (self.optimal_score - self.note_bonus) / self.base_score

    @property
    def average_without_sp(self) -> float | None:
        """Average multiplier when star power is never used.

        Returns:
            The multiplier, or ``None`` if the track has no notes.

        Example:
            >>> MultiplierResult(0, 0, 0).average_without_sp is None
            True
        """
        if not self.base_score:
            return None
        return (self.score_without_sp - self.note_bonus) / self.base_score


def drum_fills(track: Track[DrumNote], tempo_map: TempoMap) -> list[DrumFill]:
    """List every chance to activate star power on a drum track.

    Which of these appear in a run depends on the star power held at the time,
    so ``optimize`` decides that. If the chart has none, fills are generated on
    the first beat of a measure, at least four measures apart.

    Star power is activated by the last note of a fill. Some charts end their
    fills a few ticks before the downbeat, and the game still uses the note on
    the downbeat.

    Args:
        track: Drum track to search.
        tempo_map: Timing for the song.

    Returns:
        Fills in tick order.

    Example:
        >>> drum_fills(track, song.tempo_map)[0].pad  # doctest: +SKIP
        <DrumPad.GREEN: 'green'>
    """
    fills = {}
    # Leaderboard scores confirm this for gaps of 1/96 of a beat. The exact limit is unknown.
    leniency = tempo_map.resolution // 64
    for phrase in track.phrases:
        if phrase.kind is not PhraseKind.DRUM_ACTIVATION:
            continue
        if inside := track.between(phrase.tick, phrase.end + leniency):
            note = inside[-1]
            fills[note.tick] = DrumFill(phrase.tick, note.tick, activation_pad(note))
    if any(phrase.kind is PhraseKind.DRUM_ACTIVATION for phrase in track.phrases):
        return [fills[tick] for tick in sorted(fills)]
    return _generate_fills(track, tempo_map)


def _generate_fills(track: Track[DrumNote], tempo_map: TempoMap) -> list[DrumFill]:
    """Place fills in a chart that has none."""
    fills: list[DrumFill] = []
    if not track.notes:
        return fills
    leniency = 0.25  # Seconds a note may be from the start of the measure.
    end = tempo_map.tick_to_seconds(track.notes[-1].tick) + leniency
    measure = 1
    while (seconds := tempo_map.tick_to_seconds(tick := tempo_map.measure_to_tick(measure))) <= end:
        first = tempo_map.seconds_to_tick(seconds - leniency)
        last = tempo_map.seconds_to_tick(seconds + leniency)
        nearby = track.between(first, last + 1)
        if nearby:
            note = min(nearby, key=lambda item: abs(item.tick - tick))
            start = tempo_map.measure_to_tick(measure - 0.5)
            fills.append(DrumFill(start, note.tick, activation_pad(note), generated=True))
        measure += 4 if nearby else 1
    return fills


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
        Its ``total_score`` includes solo bonuses, and its ``score`` does not.

    Example:
        >>> path = optimize(track, song.tempo_map)  # doctest: +SKIP
        >>> path.notation  # doctest: +SKIP
        '0-1-0'
        >>> path.total_score  # doctest: +SKIP
        312450
    """
    if track.key.instrument is Instrument.DRUMS:
        path = _optimize_drums(cast(Track[DrumNote], track), tempo_map, rules, settings)
    else:
        path = _optimize_frets(cast(Track[FretNote], track), tempo_map, rules, settings)
    solos = solo_bonuses(track, rules=rules, double_kick=settings.double_kick)
    return replace(path, solo_bonus=sum(solo.points for solo in solos))


def _star_power(track: AnyTrack) -> list[Phrase]:
    return [phrase for phrase in track.phrases if phrase.kind is PhraseKind.STAR_POWER]


def _optimize_drums(
    track: Track[DrumNote], tempo_map: TempoMap, rules: ScoringRules, settings: PathSettings
) -> StarPowerPath:
    chords = score_drums(track, rules, dynamics=settings.dynamics, double_kick=settings.double_kick)
    played = {chord.tick for chord in chords}
    finder = DrumPathFinder(
        chords,
        _star_power(track),
        [
            (fill.start_tick, fill.activation_tick)
            for fill in drum_fills(track, tempo_map)
            if fill.activation_tick in played
        ],
        tempo_map,
        rules,
        settings.squeeze,
    )
    steps, unused = finder.best()
    return StarPowerPath(
        activations=tuple(
            Activation(
                start_tick=step.start_tick,
                end_tick=tempo_map.measure_to_tick(step.end_measure),
                phrases=step.phrases,
                overlapped=step.overlapped,
                gain=step.gain,
                skipped_fills=step.skipped_fills,
                needs_early_hit=step.needs_early_hit,
            )
            for step in steps
        ),
        score=sum(chord.points for chord in chords) + sum(step.gain for step in steps),
        unused_phrases=unused,
    )


def _optimize_frets(
    track: Track[FretNote], tempo_map: TempoMap, rules: ScoringRules, settings: PathSettings
) -> StarPowerPath:
    score = FretScore(track, tempo_map.resolution, rules)
    finder = FretPathFinder(
        track.notes,
        score,
        _star_power(track),
        tempo_map,
        rules,
        squeeze=settings.squeeze,
        early_whammy=settings.early_whammy,
        whammy=settings.whammy,
    )
    steps, unused = finder.best()
    return StarPowerPath(
        activations=tuple(
            Activation(
                start_tick=round(step.start),
                end_tick=round(step.end),
                phrases=step.phrases,
                overlapped=step.overlapped,
                gain=step.gain,
            )
            for step in steps
        ),
        score=score.total + sum(step.gain for step in steps),
        unused_phrases=unused,
        note_bonus=score.bonus,
    )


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
    path = optimize(track, tempo_map, rules=rules, settings=settings)
    return MultiplierResult(
        base_score=base_score(track, tempo_map, rules=rules, double_kick=settings.double_kick),
        score_without_sp=path.score - sum(item.gain for item in path.activations),
        optimal_score=path.score,
        note_bonus=path.note_bonus,
    )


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

        Games can be compared by choosing the rules. Bass differs the most,
        since YARG lets its multiplier reach 6x instead of 4x:

        >>> for rules in (CLONE_HERO, YARG):  # doctest: +SKIP
        ...     result = average_multipliers(song, rules=rules)[Instrument.BASS]
        ...     print(rules.name, result.average)
        Clone Hero 5.057
        YARG 7.537
    """
    return {
        key.instrument: average_multiplier(track, song.tempo_map, rules=rules, settings=settings)
        for key, track in song.tracks.items()
        if key.difficulty is difficulty and track.notes
    }
