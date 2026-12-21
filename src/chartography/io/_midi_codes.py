"""Names and numbers used in ``.mid`` charts.

Based on https://github.com/TheNathannator/GuitarGame_ChartFormats.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Final

from chartography.model import (
    Difficulty,
    DrumPad,
    Fret,
    GHLFret,
    Instrument,
    NoteFlag,
    PhraseKind,
)

EVENTS_TRACK: Final = "EVENTS"
CODA_EVENT: Final = "coda"

INSTRUMENT_TRACKS: Final = MappingProxyType(
    {
        "T1 GEMS": Instrument.GUITAR,
        "PART GUITAR": Instrument.GUITAR,
        "PART GUITAR COOP": Instrument.COOP_GUITAR,
        "PART BASS": Instrument.BASS,
        "PART RHYTHM": Instrument.RHYTHM,
        "PART KEYS": Instrument.KEYS,
        "PART GUITAR GHL": Instrument.GHL_GUITAR,
        "PART GUITAR COOP GHL": Instrument.GHL_COOP_GUITAR,
        "PART BASS GHL": Instrument.GHL_BASS,
        "PART RHYTHM GHL": Instrument.GHL_RHYTHM,
        "PART KEYS GHL": Instrument.GHL_KEYS,
        "PART DRUMS": Instrument.DRUMS,
        "PART DRUM": Instrument.DRUMS,
    }
)

VOCAL_TRACKS: Final = MappingProxyType(
    {
        "PART VOCALS": Instrument.VOCALS,
        "HARM1": Instrument.HARMONY_1,
        "HARM2": Instrument.HARMONY_2,
        "HARM3": Instrument.HARMONY_3,
        "PART HARM1": Instrument.HARMONY_1,
        "PART HARM2": Instrument.HARMONY_2,
        "PART HARM3": Instrument.HARMONY_3,
    }
)

# Pitch = base for the difficulty + offset from one of the tables below.
DIFFICULTY_BASES: Final = MappingProxyType(
    {
        Difficulty.EASY: 60,
        Difficulty.MEDIUM: 72,
        Difficulty.HARD: 84,
        Difficulty.EXPERT: 96,
    }
)

# Offset -1 is only an open note after an ENHANCED_OPENS event. Without it,
# those pitches can be hand animations.
FRET_OFFSETS: Final = MappingProxyType(
    {
        -1: Fret.OPEN,
        0: Fret.GREEN,
        1: Fret.RED,
        2: Fret.YELLOW,
        3: Fret.BLUE,
        4: Fret.ORANGE,
    }
)

GHL_OFFSETS: Final = MappingProxyType(
    {
        -2: GHLFret.OPEN,
        -1: GHLFret.WHITE_1,
        0: GHLFret.WHITE_2,
        1: GHLFret.WHITE_3,
        2: GHLFret.BLACK_1,
        3: GHLFret.BLACK_2,
        4: GHLFret.BLACK_3,
    }
)

FRET_MODIFIER_OFFSETS: Final = MappingProxyType({5: NoteFlag.FORCE_HOPO, 6: NoteFlag.FORCE_STRUM})

FOUR_LANE_OFFSETS: Final = MappingProxyType(
    {
        0: DrumPad.KICK,
        1: DrumPad.RED,
        2: DrumPad.YELLOW,
        3: DrumPad.BLUE,
        4: DrumPad.GREEN,
    }
)

FIVE_LANE_OFFSETS: Final = MappingProxyType(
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

DOUBLE_KICK_PITCH: Final = 95
TAP_PITCH: Final = 104
FLAM_PITCH: Final = 109

# On pro drums these lanes are cymbals unless a marker makes them toms, which
# is the opposite of .chart files.
TOM_MARKERS: Final = MappingProxyType({110: DrumPad.YELLOW, 111: DrumPad.BLUE, 112: DrumPad.GREEN})

# These apply to every difficulty of the instrument. Pitch 103 means star power
# in older charts, which do not use 116 and have more than one of them.
SOLO_PITCH: Final = 103
STAR_POWER_PITCH: Final = 116
VERSUS_PITCHES: Final = MappingProxyType(
    {105: PhraseKind.VERSUS_PLAYER_1, 106: PhraseKind.VERSUS_PLAYER_2}
)
FRET_LANE_PITCHES: Final = MappingProxyType({126: PhraseKind.TREMOLO, 127: PhraseKind.TRILL})
DRUM_LANE_PITCHES: Final = MappingProxyType(
    {126: PhraseKind.ROLL_SINGLE, 127: PhraseKind.ROLL_DOUBLE}
)
# Lane markers always apply to Expert. For easier difficulties, their velocity
# must be in these ranges.
LANE_VELOCITIES: Final = MappingProxyType(
    {
        Difficulty.EASY: range(21, 31),
        Difficulty.MEDIUM: range(21, 41),
        Difficulty.HARD: range(21, 51),
        Difficulty.EXPERT: range(128),
    }
)
# A big rock ending after a "coda" event. On drums, otherwise an activation.
FILL_PITCHES: Final = range(120, 125)

# Velocities, only meaningful after an ENABLE_CHART_DYNAMICS event.
GHOST_VELOCITY: Final = 1
ACCENT_VELOCITY: Final = 127

ENHANCED_OPENS_EVENT: Final = "ENHANCED_OPENS"
CHART_DYNAMICS_EVENT: Final = "ENABLE_CHART_DYNAMICS"

VOCAL_PITCHES: Final = range(36, 85)
VOCAL_PERCUSSION_PITCH: Final = 96
VOCAL_HIDDEN_PERCUSSION_PITCH: Final = 97
VOCAL_PHRASE_PITCHES: Final = (105, 106)
UNPITCHED_MARKS: Final = ("#", "^", "*")  # At the end of a lyric.
# Display hints. They do not affect which notes are sung.
VOCAL_RANGE_SHIFT_PITCH: Final = 0
VOCAL_LYRIC_SHIFT_PITCH: Final = 1

# Phase Shift SysEx payload: header, type (0), difficulty, modifier, on/off.
SYSEX_HEADER: Final = b"PS\x00"
SYSEX_ALL_DIFFICULTIES: Final = 0xFF
SYSEX_OPEN: Final = 0x01
SYSEX_TAP: Final = 0x04
