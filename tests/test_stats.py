"""HOPO resolution, note counts and density. At 120 BPM, 384 ticks are a second."""

import pytest

from chartography import Difficulty, Instrument, TempoMap, Track, TrackKey
from chartography.analysis.hopo import resolve
from chartography.analysis.stats import (
    TrackStats,
    VocalStats,
    nps_curve,
    summarize,
    tempo_stats,
    vocal_stats,
)
from chartography.model import (
    Anchor,
    DrumFlag,
    DrumNote,
    DrumPad,
    Fret,
    FretNote,
    NoteFlag,
    NoteKind,
    Phrase,
    PhraseKind,
    TempoChange,
    TimeSignature,
    VocalNote,
    VocalTrack,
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
        lanes={"Green": 3, "Red": 2},
        phrases={"star_power": 1, "solo": 1},
        sustain_seconds=0.5,
        longest_sustain_seconds=0.5,
        last_note_seconds=2.0,
    )


def test_summary_of_drums_and_empty_tracks() -> None:
    # Every pad is a note, as in Clone Hero, but the density counts each hit once.
    pads = ((DrumPad.KICK, 0, DrumFlag.NONE), (DrumPad.RED, 0, DrumFlag.GHOST))
    double = ((DrumPad.KICK, 0, DrumFlag.DOUBLE_KICK),)
    notes = [DrumNote(0, pads), DrumNote(96, double)]
    drums = Track(TrackKey(Instrument.DRUMS, Difficulty.EXPERT), notes)
    stats = TrackStats(
        notes=3,
        chords=1,
        duration_seconds=0.25,
        average_nps=8.0,
        peak_nps=2.0,
        lanes={"Kick": 2, "Red": 1},
        modifiers={"Ghost": 1, "Double kick": 1},
        last_note_seconds=0.25,
    )
    assert summarize(drums, TEMPO) == stats
    assert summarize(guitar(), TEMPO) == TrackStats()


def test_lanes_modifiers_and_sustains() -> None:
    # A disco flip plays red as a yellow cymbal; cymbals count apart from toms.
    flip = DrumFlag.DISCO_FLIP
    hits = [
        DrumNote(0, ((DrumPad.RED, 0, flip), (DrumPad.YELLOW, 0, flip))),
        DrumNote(96, ((DrumPad.YELLOW, 0, DrumFlag.CYMBAL | DrumFlag.ACCENT),)),
    ]
    drums = summarize(Track(TrackKey(Instrument.DRUMS, Difficulty.EXPERT), hits), TEMPO)
    assert drums.lanes == {"Yellow cymbal": 2, "Red": 1}
    assert drums.modifiers == {"Disco flip": 2, "Cymbal": 1, "Accent": 1}

    # Overlapping sustains count once; an open note counts in chords too.
    held = guitar(
        FretNote(0, ((G, 384),)),
        FretNote(192, ((Fret.OPEN, 384),)),
        note(1000, Fret.OPEN, R, flags=NoteFlag.FORCE_HOPO),
    )
    stats = summarize(held, TEMPO)
    assert stats.sustain_seconds == 1.5 and stats.longest_sustain_seconds == 1.0
    assert stats.open_notes == 2 and stats.lanes["Open"] == 2
    assert stats.modifiers == {"Forced HOPO": 1}


def test_tempo_summary() -> None:
    tempo = TempoMap(
        192,
        (TempoChange(0, 100.0), TempoChange(768, 200.0), TempoChange(5000, 50.0)),
        (TimeSignature(0, 4), TimeSignature(768, 7, 8), TimeSignature(1152, 4)),
        (Anchor(768, 2_400_000),),
    )
    stats = tempo_stats(tempo, 1536)  # The last tempo comes after the end, so is left out.
    assert (stats.lowest_bpm, stats.highest_bpm, stats.tempo_changes) == (100.0, 200.0, 1)
    assert stats.average_bpm == pytest.approx(8 / 3.6 * 60)
    assert stats.time_signatures == ("4/4", "7/8")
    assert (stats.time_signature_changes, stats.anchors) == (2, 1)
    assert stats.seconds == pytest.approx(3.6)
    assert tempo_stats(TempoMap(192), 0).average_bpm == 120.0


def test_vocal_summary() -> None:
    part = VocalTrack(
        Instrument.HARMONY_1,
        [VocalNote(0, 96, 50, "a"), VocalNote(96, 96, 70, "b"), VocalNote(192, 0, None, "c#")],
        percussion=[300, 400],
        phrases=[Phrase(0, 300, PhraseKind.LYRICS), Phrase(0, 100, PhraseKind.STAR_POWER)],
    )
    assert vocal_stats(part) == VocalStats(3, 2, 1, 50, 70, 2, 1, 1)
    assert vocal_stats(VocalTrack(Instrument.VOCALS)) == VocalStats()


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


def test_density_of_vocals() -> None:
    # The same eight notes, sung: a vocal part is measured as a track is.
    part = VocalTrack(Instrument.VOCALS, [VocalNote(tick * 48, 24, 60, "la") for tick in range(8)])
    curve = dict(nps_curve(part, TEMPO))
    assert curve[0.5] == 8 and curve[1.25] == 2
    assert nps_curve(VocalTrack(Instrument.HARMONY_1), TEMPO) == []
