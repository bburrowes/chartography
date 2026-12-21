"""Scores and paths for fretted instruments, on charts small enough to check by hand.

At 120 BPM in 4/4 with a resolution of 192, a measure is 768 ticks and 2 seconds.
"""

import math
import random
from dataclasses import replace
from itertools import combinations

import pytest

from chartography import Difficulty, Instrument, TempoMap, Track, TrackKey
from chartography.analysis.rules import CLONE_HERO, YARG
from chartography.analysis.scoring import base_score
from chartography.analysis.starpower import PathSettings, average_multiplier, optimize
from chartography.model import Fret, FretNote, Phrase, PhraseKind

MEASURE = 768
TEMPO = TempoMap(192)
EXACT = PathSettings(squeeze=0, early_whammy=0)
G, R, Y = Fret.GREEN, Fret.RED, Fret.YELLOW


def chart(
    notes: list[FretNote],
    phrases: list[tuple[int, int]] | None = None,
    instrument: Instrument = Instrument.GUITAR,
) -> Track[FretNote]:
    found = [Phrase(start, end - start, PhraseKind.STAR_POWER) for start, end in phrases or []]
    return Track(TrackKey(instrument, Difficulty.EXPERT), notes, found)


def beats(measures: int, length: int = 0) -> list[FretNote]:
    return [FretNote(tick, ((G, length),)) for tick in range(0, measures * MEASURE, 192)]


# --- Scoring


def scores(track: Track[FretNote]) -> tuple[int, int]:
    result = average_multiplier(track, TEMPO)
    return result.base_score, result.score_without_sp


def test_chords_count_once_for_combo() -> None:
    chords = [FretNote(tick * 192, ((G, 0), (R, 0))) for tick in range(12)]
    # 9 chords at 1x and 3 at 2x, and 2 bonus points for each chord.
    assert scores(chart(chords)) == (1200, 100 * (9 + 6) + 24)


def test_sustains_use_whole_steps() -> None:
    # Points come every 7 ticks, since 192 / 25 is rounded down: 192 / 7 is 27.4.
    held = chart([FretNote(0, ((G, 192),))])
    assert scores(held) == (75, 50 + 28 + 2)
    yarg = average_multiplier(held, TEMPO, rules=YARG)
    assert yarg.score_without_sp == 75


def test_chords_only_multiply_sustains_that_differ() -> None:
    assert scores(chart([FretNote(0, ((G, 192), (R, 192)))])) == (125, 100 + 28 + 2)
    uneven = chart([FretNote(0, ((G, 192), (R, 96)))])
    # Lengths of 192 and 96 give 28 and 14 points, and the bonus counts twice.
    assert scores(uneven) == (100 + math.ceil(25 * 1.5), 100 + 28 + 14 + 4)


def test_multiplier_rises_in_the_middle_of_a_sustain() -> None:
    notes = [FretNote(tick * 192, ((G, 0),)) for tick in range(8)]
    notes += [FretNote(8 * 192, ((G, 384),)), FretNote(9 * 192, ((R, 0),))]
    # 55 points in total, of which 27 come by the tenth note and 28 after it.
    assert scores(chart(notes))[1] == 9 * 50 + 100 + 27 + 28 * 2 + 20


def test_short_sustain_uses_the_multiplier_of_its_own_note() -> None:
    notes = [FretNote(tick * 192, ((G, 0),)) for tick in range(9)]
    notes.append(FretNote(9 * 192, ((G, 48),)))
    # The tenth note raises the multiplier before its 7 sustain points.
    assert scores(chart(notes))[1] == 9 * 50 + 100 + 14 + 20


def test_a_lane_played_again_cuts_its_sustain() -> None:
    notes = [FretNote(0, ((G, 384),)), FretNote(192, ((G, 0),))]
    assert scores(chart(notes)) == (150, 100 + 28 + 28 + 4)


@pytest.mark.parametrize("instrument", [Instrument.BASS, Instrument.GHL_BASS])
def test_bass_is_scored_separately_for_each_game(instrument: Instrument) -> None:
    phrases = [(0, 200), (768, 968)]
    bass = chart(beats(20), phrases, instrument)
    guitar = chart(beats(20), phrases)

    clone_hero = average_multiplier(bass, TEMPO, rules=CLONE_HERO, settings=EXACT)
    assert clone_hero == average_multiplier(guitar, TEMPO, settings=EXACT)
    assert clone_hero.score_without_sp == 50 * (9 + 20 + 30 + 4 * 51) + 160

    yarg = average_multiplier(bass, TEMPO, rules=YARG, settings=EXACT)
    assert yarg.score_without_sp == 50 * (9 + 20 + 30 + 40 + 50 + 6 * 31)
    # Star power covers 17 notes in both games, but adds 6x instead of 4x.
    assert yarg.optimal_score - yarg.score_without_sp == 17 * 50 * 6
    assert clone_hero.optimal_score - clone_hero.score_without_sp == 17 * 50 * 4


def test_only_bass_goes_past_four_in_yarg() -> None:
    guitar = average_multiplier(chart(beats(20)), TEMPO, rules=YARG)
    assert guitar.score_without_sp == 50 * (9 + 20 + 30 + 4 * 51)


def test_average_leaves_out_the_note_bonus() -> None:
    result = average_multiplier(chart(beats(200)), TEMPO)
    assert result.note_bonus == 2 * 800
    rules = replace(CLONE_HERO, note_bonus=0)
    plain = average_multiplier(chart(beats(200)), TEMPO, rules=rules)
    assert result.score_without_sp == plain.score_without_sp + 2 * 800
    assert result.average_without_sp == plain.average_without_sp
    assert result.average_without_sp is not None and result.average_without_sp < 4


# --- Paths


def test_activates_where_it_covers_the_most() -> None:
    busy = [FretNote(tick, ((G, 0),)) for tick in range(20 * MEASURE, 24 * MEASURE, 48)]
    notes = [note for note in beats(40) if not 20 * MEASURE <= note.tick < 24 * MEASURE] + busy
    notes.sort(key=lambda note: note.tick)
    path = optimize(chart(notes, [(0, 200), (768, 968)]), TEMPO, settings=EXACT)
    (activation,) = path.activations
    # The last note covered is on the beat where star power runs out.
    assert (activation.start_tick, activation.end_tick) == (20 * MEASURE, 24 * MEASURE)
    assert activation.gain == 65 * 200
    assert path.notation == "2"


def test_whammy_fills_the_bar() -> None:
    # Half a bar takes 15 beats of whammy.
    held = FretNote(0, ((G, 16 * 192),))
    notes = [held, *(FretNote(tick * 192, ((R, 0),)) for tick in range(20, 60))]
    track = chart(notes, [(0, 10)])
    # The phrase gives a quarter, so 7.5 beats of whammy are enough.
    path = optimize(track, TEMPO, settings=EXACT)
    assert len(path.activations) == 1
    assert path.notation == "1"
    lazy = PathSettings(squeeze=0, early_whammy=0, whammy=0)
    assert optimize(track, TEMPO, settings=lazy).activations == ()


def test_can_activate_in_the_middle_of_a_sustain() -> None:
    start = 8 * MEASURE
    notes = [*beats(8), FretNote(start, ((R, 12 * MEASURE),))]
    # The second phrase ends on the sustained note, so it is too late to
    # activate before it.
    still = PathSettings(squeeze=0, whammy=0)
    path = optimize(chart(notes, [(0, 200), (start, start + 10)]), TEMPO, settings=still)
    (activation,) = path.activations
    assert start <= activation.start_tick <= start + 8 * MEASURE
    assert activation.end_tick - activation.start_tick == 4 * MEASURE


def random_chart(rng: random.Random, *, sustains: bool) -> Track[FretNote]:
    notes = []
    tick = 0
    while tick < 22 * MEASURE:
        gap = rng.choice([96, 192, 192, 384])
        length = rng.choice([0, 0, gap // 2, gap]) if sustains else 0
        notes.append(FretNote(tick, ((rng.choice([G, R, Y]), length),)))
        tick += gap
    starts = sorted(rng.sample(range(0, 20 * 4, 5), 5))
    return chart(notes, [(start * 192, (start + 2) * 192) for start in starts])


Event = tuple[float, int, str, float]
Span = tuple[int, int]


def happenings(track: Track[FretNote]) -> tuple[list[Event], list[Span]]:
    """List what happens in a chart, and where whammy can be used.

    Each event has a position, an order at that position, a kind and an amount.
    """
    events: list[Event] = []
    spans = []
    finishes = set()
    for phrase in track.phrases:
        inside = [note for note in track.notes if phrase.tick <= note.tick < phrase.end]
        if inside:
            finishes.add(inside[-1].tick)
        spans += [(n.tick, n.tick + n.lanes[0][1]) for n in inside if n.lanes[0][1]]
    for count, note in enumerate(track.notes, start=1):
        multiplier = min(count // 10 + 1, 4)
        events.append((note.tick, 2, "points", 50 * multiplier))
        if note.tick in finishes:
            events.append((note.tick, 3, "phrase", 0))
        length = note.lanes[0][1]
        if length:
            total = math.ceil(length / 7)
            burst = max(length - 48, 0)
            single = [k * 7 for k in range(1, total + 1) if k * 7 < burst]
            events += [(note.tick + at, 0, "points", multiplier) for at in single]
            rest = (total - len(single)) * multiplier
            # A short sustain is paid with its note, and only then a phrase ends.
            events.append((note.tick + burst, 0 if burst else 2, "points", rest))
    for edge in {edge for span in spans for edge in span}:
        events.append((edge, 0, "edge", 0))
    return events, spans


def play(chart: tuple[list[Event], list[Span]], wanted: list[float], *, whammy: bool = True) -> int:
    """Play a chart and return the points gained from star power.

    This shares no code with the search. Star power is activated at each wanted
    position, just before anything there is paid, if there is enough of it.
    """
    events, spans = chart
    events = events + [(at, 1, "activate", 0) for at in wanted]
    gained, bar, active, now = 0.0, 0.0, False, 0.0
    for at, _, kind, amount in sorted(events):
        held = whammy and any(start <= now < end for start, end in spans)
        bar += (at - now) * ((held / 30 / 192) - (active / 32 / 192))
        bar, now = min(bar, 1.0), at
        if active and bar < -1e-9:
            active, bar = False, 0.0
        if kind == "activate" and bar >= 0.5 - 1e-9:
            active = True
        elif kind == "points" and active:
            gained += amount
        elif kind == "phrase":
            bar = min(bar + 0.25, 1.0)
    return round(gained)


@pytest.mark.parametrize("seed", range(12))
def test_matches_every_pair_of_activations_without_sustains(seed: int) -> None:
    track = random_chart(random.Random(seed), sustains=False)
    path = optimize(track, TEMPO, settings=EXACT)
    # A tiny delay would miss the note, so activating on a note covers it.
    places = [float(note.tick) for note in track.notes]
    events = happenings(track)
    best = max(play(events, list(pair)) for pair in combinations(places, 2))
    assert sum(item.gain for item in path.activations) == best


@pytest.mark.parametrize("seed", range(20))
def test_no_way_of_playing_beats_the_path(seed: int) -> None:
    rng = random.Random(seed)
    track = random_chart(rng, sustains=True)
    path = optimize(track, TEMPO, settings=EXACT)
    claimed = sum(item.gain for item in path.activations)
    events = happenings(track)
    end = track.notes[-1].tick
    for _ in range(150):
        wanted = sorted(rng.uniform(0, end) for _ in range(rng.randint(1, 4)))
        wanted = [round(at / 48) * 48.0 if rng.random() < 0.7 else at for at in wanted]
        assert play(events, wanted, whammy=rng.random() < 0.9) <= claimed


@pytest.mark.parametrize("seed", range(20))
def test_the_path_can_be_played(seed: int) -> None:
    track = random_chart(random.Random(seed), sustains=True)
    # Playing exactly on time and always whammying, with no choice of when to
    # stop, should come close to what the path promises.
    path = optimize(track, TEMPO, settings=EXACT)
    claimed = sum(item.gain for item in path.activations)
    played = play(happenings(track), [float(item.start_tick) for item in path.activations])
    assert claimed * 0.9 <= played <= claimed


def test_perfect_play_is_never_worse() -> None:
    for seed in range(10):
        track = random_chart(random.Random(seed), sustains=True)
        assert optimize(track, TEMPO).score >= optimize(track, TEMPO, settings=EXACT).score


def test_empty_track() -> None:
    result = average_multiplier(chart([]), TEMPO)
    assert result.optimal_score == 0
    assert result.average is None
    assert base_score(chart([]), TEMPO, rules=CLONE_HERO) == 0
