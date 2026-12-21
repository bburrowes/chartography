"""Names and numbers used in ``.chart`` files.

Based on https://github.com/TheNathannator/GuitarGame_ChartFormats.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Final

from chartography.model import (
    Difficulty,
    DrumFlag,
    DrumPad,
    Fret,
    GHLFret,
    Instrument,
    NoteFlag,
    PhraseKind,
    TrackKey,
)

DIFFICULTY_PREFIXES: Final = MappingProxyType(
    {
        "Easy": Difficulty.EASY,
        "Medium": Difficulty.MEDIUM,
        "Hard": Difficulty.HARD,
        "Expert": Difficulty.EXPERT,
    }
)

# "SingleBass" is left out: it is a legacy GH3 track whose meaning is unclear.
INSTRUMENT_SUFFIXES: Final = MappingProxyType(
    {
        "Single": Instrument.GUITAR,
        "DoubleGuitar": Instrument.COOP_GUITAR,
        "DoubleBass": Instrument.BASS,
        "DoubleRhythm": Instrument.RHYTHM,
        "Keyboard": Instrument.KEYS,
        "Drums": Instrument.DRUMS,
        "GHLGuitar": Instrument.GHL_GUITAR,
        "GHLCoop": Instrument.GHL_COOP_GUITAR,
        "GHLBass": Instrument.GHL_BASS,
        "GHLRhythm": Instrument.GHL_RHYTHM,
        "GHLKeys": Instrument.GHL_KEYS,
    }
)

TRACK_SECTIONS: Final = MappingProxyType(
    {
        prefix + suffix: TrackKey(instrument, difficulty)
        for prefix, difficulty in DIFFICULTY_PREFIXES.items()
        for suffix, instrument in INSTRUMENT_SUFFIXES.items()
    }
)

FRET_NOTES: Final = MappingProxyType(
    {
        0: Fret.GREEN,
        1: Fret.RED,
        2: Fret.YELLOW,
        3: Fret.BLUE,
        4: Fret.ORANGE,
        7: Fret.OPEN,
    }
)

GHL_NOTES: Final = MappingProxyType(
    {
        0: GHLFret.WHITE_1,
        1: GHLFret.WHITE_2,
        2: GHLFret.WHITE_3,
        3: GHLFret.BLACK_1,
        4: GHLFret.BLACK_2,
        7: GHLFret.OPEN,
        8: GHLFret.BLACK_3,
    }
)

# Shared by 5-fret and 6-fret. Tap wins when both are present.
FRET_MODIFIERS: Final = MappingProxyType({5: NoteFlag.FLIP, 6: NoteFlag.TAP})

FOUR_LANE_NOTES: Final = MappingProxyType(
    {
        0: DrumPad.KICK,
        1: DrumPad.RED,
        2: DrumPad.YELLOW,
        3: DrumPad.BLUE,
        4: DrumPad.GREEN,
    }
)

# Lane 4 is orange here but green on a 4-lane kit.
FIVE_LANE_NOTES: Final = MappingProxyType(
    {
        0: DrumPad.KICK,
        1: DrumPad.RED,
        2: DrumPad.YELLOW,
        3: DrumPad.BLUE,
        4: DrumPad.ORANGE,
        5: DrumPad.GREEN,
    }
)

# On a 5-lane kit, these lanes are always cymbals.
FIVE_LANE_CYMBALS: Final = frozenset({DrumPad.YELLOW, DrumPad.ORANGE})

DOUBLE_KICK_NOTE: Final = 32

# Modifier number -> (note number it applies to, flag). Notes are toms unless
# marked as cymbals, which is the opposite of MIDI.
DRUM_MODIFIERS: Final = MappingProxyType(
    {
        **{33 + lane: (lane, DrumFlag.ACCENT) for lane in range(1, 6)},
        **{39 + lane: (lane, DrumFlag.GHOST) for lane in range(1, 6)},
        **{64 + lane: (lane, DrumFlag.CYMBAL) for lane in range(2, 5)},
    }
)

FRET_PHRASES: Final = MappingProxyType(
    {
        0: PhraseKind.VERSUS_PLAYER_1,
        1: PhraseKind.VERSUS_PLAYER_2,
        2: PhraseKind.STAR_POWER,
    }
)

DRUM_PHRASES: Final = MappingProxyType(
    {
        2: PhraseKind.STAR_POWER,
        64: PhraseKind.DRUM_ACTIVATION,  # Includes its end tick.
        65: PhraseKind.ROLL_SINGLE,
        66: PhraseKind.ROLL_DOUBLE,
    }
)

# Solos are local text events. Notes on the end event belong to the solo.
SOLO_START: Final = "solo"
SOLO_END: Final = "soloend"
