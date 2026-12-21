"""Drum paths on small charts that can be worked out by hand.

At 120 BPM in 4/4 with a resolution of 192, a measure is 768 ticks and 2 seconds.
"""

import random

import pytest

from chartography import Difficulty, Instrument, TempoMap, Track, TrackKey
from chartography.analysis._drum_path import DrumPathFinder
from chartography.analysis._drum_score import score_drums
from chartography.analysis.rules import CLONE_HERO, YARG
from chartography.analysis.scoring import base_score, star_cutoffs
from chartography.analysis.starpower import (
    PathSettings,
    average_multiplier,
    drum_fills,
    optimize,
)
from chartography.model import DrumFlag, DrumKit, DrumNote, DrumPad, Phrase, PhraseKind, TempoChange

MEASURE = 768
TEMPO = TempoMap(192)
NO_SQUEEZE = PathSettings(squeeze=0)


def chart(
    measures: int, phrases: list[float], fills: list[float], *, per_measure: int = 4
) -> Track[DrumNote]:
    """Snare on every beat, half-measure phrases, and half-measure fills ending at a measure."""
    step = MEASURE // per_measure
    notes = [
        DrumNote(tick, ((DrumPad.RED, 0, DrumFlag.NONE),))
        for tick in range(0, measures * MEASURE, step)
    ]
    found = [Phrase(int(at * MEASURE), MEASURE // 2, PhraseKind.STAR_POWER) for at in phrases] + [
        Phrase(int((at - 0.5) * MEASURE), MEASURE // 2 + 1, PhraseKind.DRUM_ACTIVATION)
        for at in fills
    ]
    key = TrackKey(Instrument.DRUMS, Difficulty.EXPERT)
    return Track(key, notes, found, drum_kit=DrumKit.FOUR_LANE_PRO)


def starts(track: Track[DrumNote], settings: PathSettings = NO_SQUEEZE) -> list[float]:
    path = optimize(track, TEMPO, settings=settings)
    return [item.start_tick / MEASURE for item in path.activations]


# --- Scoring


def test_scores_without_star_power() -> None:
    track = chart(10, [], [])
    # 9 notes at 1x, 10 at 2x, 10 at 3x and 11 at 4x.
    result = average_multiplier(track, TEMPO)
    assert result.score_without_sp == 50 * (9 + 20 + 30 + 44)
    assert result.optimal_score == result.score_without_sp
    assert base_score(track, TEMPO) == 2000
    assert star_cutoffs(track, TEMPO) == {3: 2000, 4: 4000, 5: 5600, 6: 7200, 7: 8800}
    assert star_cutoffs(track, TEMPO, rules=YARG) == {}


def test_dynamics_and_double_kicks_can_be_left_out() -> None:
    track = chart(1, [], [])
    track.notes = [
        DrumNote(0, ((DrumPad.KICK, 0, DrumFlag.DOUBLE_KICK),)),
        DrumNote(192, ((DrumPad.RED, 0, DrumFlag.GHOST),)),
    ]
    assert base_score(track, TEMPO) == 150
    assert base_score(track, TEMPO, double_kick=False) == 100
    assert base_score(track, TEMPO, rules=YARG) == 120
    modest = average_multiplier(track, TEMPO, settings=PathSettings(dynamics=False))
    assert modest.score_without_sp == 100


# --- Fills


def test_fills_use_the_last_note_inside_them() -> None:
    track = chart(4, [], [2])
    track.notes = [note for note in track.notes if note.tick != 2 * MEASURE]
    (fill,) = drum_fills(track, TEMPO)
    assert (fill.start_tick, fill.activation_tick) == (1152, 1344)
    assert not fill.generated


@pytest.mark.parametrize(("gap", "expected"), [(3, 4 * 480), (30, 3 * 480)])
def test_fills_that_end_just_before_the_downbeat_use_it(gap: int, expected: int) -> None:
    pads = ((DrumPad.RED, 0, DrumFlag.NONE),)
    notes = [DrumNote(beat * 480, pads) for beat in range(8)]
    fill = Phrase(960, 960 - gap, PhraseKind.DRUM_ACTIVATION)
    track = Track(TrackKey(Instrument.DRUMS, Difficulty.EXPERT), notes, [fill])
    assert [found.activation_tick for found in drum_fills(track, TempoMap(480))] == [expected]


def test_fills_are_generated_when_there_are_none() -> None:
    track = chart(12, [], [])
    # Nothing is played on the first beat of measure 1, so the next one is used.
    track.notes = [note for note in track.notes if note.tick != MEASURE]
    fills = drum_fills(track, TEMPO)
    assert [fill.activation_tick / MEASURE for fill in fills] == [2, 6, 10]
    assert all(fill.generated for fill in fills)
    assert fills[0].start_tick == 1.5 * MEASURE


# --- Paths


def test_half_a_bar_lasts_four_measures() -> None:
    path = optimize(chart(20, [1, 2], [6]), TEMPO, settings=NO_SQUEEZE)
    (activation,) = path.activations
    assert (activation.start_tick, activation.end_tick) == (6 * MEASURE, 10 * MEASURE)
    # Four measures of four notes, and the one on the beat where it runs out.
    # It starts on the 25th note, so the first five are at 3x.
    assert activation.gain == 50 * (5 * 3 + 12 * 4)
    assert path.notation == "0"


def test_one_phrase_is_not_enough() -> None:
    assert starts(chart(20, [1], [6, 10])) == []


def test_fill_delay_follows_the_tempo() -> None:
    # A fill starts 1.25 measures after the second phrase, at any tempo.
    track = chart(20, [1, 2], [4])
    for bpm in (60, 120, 240):
        path = optimize(track, TempoMap(192, (TempoChange(0, bpm),)), settings=NO_SQUEEZE)
        assert [item.start_tick for item in path.activations] == [4 * MEASURE]


def test_fill_needs_a_measure_after_the_second_phrase() -> None:
    # The second phrase ends on its last note, at 2.25 measures. A fill that ends
    # at measure 4 starts at 3.5, and one that ends at 3 at 2.5.
    assert starts(chart(20, [1, 2], [3])) == []
    assert starts(chart(20, [1, 2], [4])) == [4]
    yarg = optimize(chart(20, [1, 2], [3]), TEMPO, rules=YARG, settings=NO_SQUEEZE)
    assert len(yarg.activations) == 1


def test_fill_that_only_appears_after_an_early_hit() -> None:
    track = chart(20, [1, 2], [4])
    # Start the fill 0.05 seconds too soon.
    late_start = 3.25 * MEASURE - 0.05 * 384
    track.phrases[-1] = Phrase(
        round(late_start), round(4 * MEASURE - late_start) + 1, PhraseKind.DRUM_ACTIVATION
    )
    assert starts(track) == []
    path = optimize(track, TEMPO)
    assert path.notation == "0(E)"


def test_skips_a_fill_to_use_a_fuller_part() -> None:
    track = chart(30, [1, 2], [5, 15])
    busy = [
        DrumNote(tick, ((DrumPad.RED, 0, DrumFlag.NONE),))
        for tick in range(15 * MEASURE, 19 * MEASURE, 48)
    ]
    quiet = [n for n in track.notes if not 15 * MEASURE <= n.tick < 19 * MEASURE]
    track.notes = sorted(quiet + busy, key=lambda note: note.tick)
    path = optimize(track, TEMPO, settings=NO_SQUEEZE)
    assert [item.start_tick for item in path.activations] == [15 * MEASURE]
    assert path.notation == "1"


def test_phrase_during_star_power_extends_it() -> None:
    path = optimize(chart(30, [1, 2, 8], [6]), TEMPO, settings=NO_SQUEEZE)
    (activation,) = path.activations
    assert activation.overlapped == 1
    assert activation.end_tick == 12 * MEASURE


def test_extending_cannot_pass_a_full_bar() -> None:
    path = optimize(chart(30, [1, 2, 3, 4, 7], [6]), TEMPO, settings=NO_SQUEEZE)
    (activation,) = path.activations
    # The phrase finishes at 7.25, when 6.75 measures are left, so it fills the bar.
    assert activation.end_tick == 15.25 * MEASURE


def test_squeezing_covers_a_note_just_out_of_reach() -> None:
    track = chart(20, [1, 2], [6])
    extra = DrumNote(10 * MEASURE + 30, ((DrumPad.RED, 0, DrumFlag.NONE),))
    track.notes = sorted([*track.notes, extra], key=lambda note: note.tick)
    careful = optimize(track, TEMPO, settings=NO_SQUEEZE).activations[0].gain
    assert optimize(track, TEMPO).activations[0].gain == careful + 200


def test_phrase_can_be_saved_by_hitting_it_late() -> None:
    # The third phrase finishes just as star power runs out. Saving it allows a
    # second activation, which is worth more than two extra measures. The chart
    # ends soon after the last fill, so saving everything for it is no use.
    track = chart(24, [1, 2, 9.75, 14], [6, 20])
    path = optimize(track, TEMPO)
    assert [item.overlapped for item in path.activations] == [0, 0]
    assert len(path.activations) == 2


def random_chart(rng: random.Random) -> Track[DrumNote]:
    phrases = sorted(rng.sample([x / 2 for x in range(2, 76)], 7))
    fills = sorted(rng.sample(range(3, 40), 8))
    track = chart(40, phrases, [float(x) for x in fills])
    track.notes = [note for note in track.notes if rng.random() < 0.8]
    return track


def play(track: Track[DrumNote], taken: set[int], offsets: dict[int, float]) -> int:
    """Play a chart note by note and return the points gained from star power.

    This shares no code with the search. ``taken`` holds the activation ticks to
    hit, and ``offsets`` how late each note is hit in seconds.
    """
    points = {}
    for count, note in enumerate(track.notes, start=1):
        points[note.tick] = 50 * min(count // 10 + 1, 4)
    finishes = set()
    for phrase in track.phrases:
        inside = [n.tick for n in track.notes if phrase.tick <= n.tick < phrase.end]
        if phrase.kind is PhraseKind.STAR_POWER and inside:
            finishes.add(inside[-1])
    fills = {}
    for phrase in track.phrases:
        inside = [n.tick for n in track.notes if phrase.tick <= n.tick < phrase.end]
        if phrase.kind is PhraseKind.DRUM_ACTIVATION and inside:
            fills[inside[-1]] = phrase.tick / 384

    gained, bar, active, ready_at = 0, 0.0, False, float("inf")
    last_measure = 0.0
    for tick in sorted(points, key=lambda t: t / 384 + offsets.get(t, 0)):
        seconds = tick / 384 + offsets.get(tick, 0)
        measure = seconds / 2
        if active:
            bar -= (measure - last_measure) / 8
            if bar < -1e-9:
                active, bar = False, 0.0
        last_measure = measure
        if tick in taken and not active and bar >= 0.5 and fills[tick] >= ready_at + 2 - 1e-9:
            active, ready_at = True, float("inf")
        if active:
            gained += points[tick]
        if tick in finishes:
            bar = min(1.0, bar + 0.25)
            if not active and bar >= 0.5:
                ready_at = min(ready_at, seconds)
    return gained


@pytest.mark.parametrize("seed", range(25))
def test_no_way_of_playing_beats_the_path(seed: int) -> None:
    rng = random.Random(seed)
    track = random_chart(rng)
    fills = [fill.activation_tick for fill in drum_fills(track, TEMPO)]
    choices = [{t for i, t in enumerate(fills) if mask >> i & 1} for mask in range(1 << len(fills))]
    exact = optimize(track, TEMPO, settings=NO_SQUEEZE)
    best = max(play(track, taken, {}) for taken in choices)
    assert sum(item.gain for item in exact.activations) == best

    ticks = [note.tick for note in track.notes]
    windows = {}
    for before, tick, after in zip([-9999, *ticks], ticks, [*ticks[1:], 99999], strict=False):
        windows[tick] = CLONE_HERO.drum_hit_window((tick - before) / 384, (after - tick) / 384)
    squeezed = sum(item.gain for item in optimize(track, TEMPO).activations)
    assert squeezed >= best
    for _ in range(150):
        offsets = {t: rng.choice((-1, 0, 1, rng.uniform(-1, 1))) * windows[t] for t in ticks}
        # Half a tick of rounding is allowed for, since hit times become ticks.
        offsets = {t: offset * 0.97 for t, offset in offsets.items()}
        assert play(track, rng.choice(choices), offsets) <= squeezed


@pytest.mark.parametrize("seed", range(40))
def test_matches_an_exhaustive_search(seed: int) -> None:
    rng = random.Random(seed)
    track = random_chart(rng)
    squeeze = rng.choice([0.0, 0.5, 1.0])
    finder = DrumPathFinder(
        score_drums(track, CLONE_HERO, dynamics=True, double_kick=True),
        [p for p in track.phrases if p.kind is PhraseKind.STAR_POWER],
        [(fill.start_tick, fill.activation_tick) for fill in drum_fills(track, TEMPO)],
        TEMPO,
        CLONE_HERO,
        squeeze,
    )

    def explore(state: int) -> int:
        return max(
            (s.gain + explore(following) for s, following in finder._steps(state)), default=0
        )

    steps, _ = finder.best()
    assert sum(step.gain for step in steps) == explore(0)
