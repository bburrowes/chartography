"""HOPO resolution, note counts and density. At 120 BPM, 384 ticks are a second."""

import pytest

from chartography import Difficulty, Instrument, TempoMap, Track, TrackKey
from chartography.analysis.hopo import resolve
from chartography.analysis.stats import TrackStats, nps_curve, summarize
from chartography.model import (
    DrumFlag,
    DrumNote,
    DrumPad,
    Fret,
    FretNote,
    NoteFlag,
    NoteKind,
    Phrase,
    PhraseKind,
)

TEMPO = TempoMap(192)
G, R = Fret.GREEN, Fret.RED
STRUM, HOPO, TAP = NoteKind.STRUM, NoteKind.HOPO, NoteKind.TAP


def guitar(*notes: FretNote, from_chord: bool = True) -> Track[FretNote]:
    key = TrackKey(Instrument.GUITAR, Difficulty.EXPERT)
    return Track(key, list(notes), hopo_threshold=65, hopo_from_chord=from_chord)


def note(tick: int, *lanes: Fret, flags: NoteFlag = NoteFlag.NONE) -> FretNote:
    return FretNote(tick, tuple((lane, 0) for lane in lanes), flags)


def test_natural_hopos() -> None:
    track = guitar(
        note(0, G),
        note(65, R),  # Close enough and different.
        note(131, G),  # One tick too far.
        note(150, G),  # A repeat.
        note(160, G, R),  # A chord.
    )
    assert resolve(track, TEMPO) == [STRUM, HOPO, STRUM, STRUM, STRUM]
    assert resolve(track, TEMPO, threshold=66)[2] is HOPO


def test_modifiers() -> None:
    flags = [NoteFlag.FLIP, NoteFlag.FLIP, NoteFlag.FORCE_STRUM, NoteFlag.FORCE_HOPO]
    lanes = [G, R, G, G]
    notes = [
        note(tick * 48, lane, flags=flag)
        for tick, (lane, flag) in enumerate(zip(lanes, flags, strict=True))
    ]
    notes.append(note(1000, G, R, flags=NoteFlag.TAP | NoteFlag.FLIP))
    notes.append(note(2000, G, R, flags=NoteFlag.FLIP))
    assert resolve(guitar(*notes), TEMPO) == [HOPO, STRUM, STRUM, HOPO, TAP, HOPO]


def test_formats_differ_after_a_chord_with_the_same_note() -> None:
    notes = (note(0, G, R), note(48, G))
    assert resolve(guitar(*notes), TEMPO)[1] is HOPO
    assert resolve(guitar(*notes, from_chord=False), TEMPO)[1] is STRUM


def test_summary() -> None:
    track = guitar(note(0, G), note(48, R), note(384, G, R), FretNote(768, ((G, 192),)))
    track.phrases = [Phrase(0, 10, PhraseKind.STAR_POWER), Phrase(0, 10, PhraseKind.SOLO)]
    assert summarize(track, TEMPO) == TrackStats(
        notes=4,
        chords=1,
        strums=3,
        hopos=1,
        sustains=1,
        duration_seconds=2.0,
        average_nps=2.0,
        peak_nps=2.0,
        star_power_phrases=1,
        solos=1,
    )


def test_summary_of_drums_and_empty_tracks() -> None:
    # Every pad is a note, as in Clone Hero, but the density counts each hit once.
    pads = ((DrumPad.KICK, 0, DrumFlag.NONE), (DrumPad.RED, 0, DrumFlag.GHOST))
    double = ((DrumPad.KICK, 0, DrumFlag.DOUBLE_KICK),)
    notes = [DrumNote(0, pads), DrumNote(96, double)]
    drums = Track(TrackKey(Instrument.DRUMS, Difficulty.EXPERT), notes)
    stats = TrackStats(notes=3, chords=1, duration_seconds=0.25, average_nps=8.0, peak_nps=2.0)
    assert summarize(drums, TEMPO) == stats
    assert summarize(guitar(), TEMPO) == TrackStats()


def test_density() -> None:
    track = guitar(*(note(tick * 48, G) for tick in range(8)))
    curve = dict(nps_curve(track, TEMPO))
    assert curve[0.5] == 8
    assert curve[1.25] == 2  # The last two notes, at 0.75 and 0.875 seconds.
    assert nps_curve(track, TEMPO)[-1][1] == 0
    assert max(value for _, value in nps_curve(track, TEMPO, window=0.5)) == 8
    assert nps_curve(guitar(), TEMPO) == []
    with pytest.raises(ValueError, match="window"):
        nps_curve(track, TEMPO, window=0)
