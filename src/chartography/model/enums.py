"""Enumerations shared by the whole package."""

from __future__ import annotations

from enum import Enum, Flag, IntEnum, auto


class InstrumentFamily(Enum):
    """Groups of instruments that share a note type."""

    FIVE_FRET = auto()
    SIX_FRET = auto()
    DRUMS = auto()
    VOCALS = auto()


class Instrument(Enum):
    """A playable part."""

    GUITAR = "guitar"
    COOP_GUITAR = "coop_guitar"
    BASS = "bass"
    RHYTHM = "rhythm"
    KEYS = "keys"
    GHL_GUITAR = "ghl_guitar"
    GHL_COOP_GUITAR = "ghl_coop_guitar"
    GHL_BASS = "ghl_bass"
    GHL_RHYTHM = "ghl_rhythm"
    GHL_KEYS = "ghl_keys"
    DRUMS = "drums"
    VOCALS = "vocals"
    HARMONY_1 = "harmony_1"
    HARMONY_2 = "harmony_2"
    HARMONY_3 = "harmony_3"

    @property
    def family(self) -> InstrumentFamily:
        """The family this instrument belongs to, which decides its note type.

        Returns:
            The instrument family.

        Example:
            >>> Instrument.GHL_BASS.family
            <InstrumentFamily.SIX_FRET: 2>
        """
        if self is Instrument.DRUMS:
            return InstrumentFamily.DRUMS
        if self is Instrument.VOCALS or self.value.startswith("harmony"):
            return InstrumentFamily.VOCALS
        if self.value.startswith("ghl"):
            return InstrumentFamily.SIX_FRET
        return InstrumentFamily.FIVE_FRET


class Difficulty(IntEnum):
    """Chart difficulty, ordered from easiest to hardest."""

    EASY = 0
    MEDIUM = 1
    HARD = 2
    EXPERT = 3


class Fret(Enum):
    """Lanes on a 5-fret instrument."""

    OPEN = "open"
    GREEN = "green"
    RED = "red"
    YELLOW = "yellow"
    BLUE = "blue"
    ORANGE = "orange"


class GHLFret(Enum):
    """Lanes on a 6-fret (Guitar Hero Live) instrument."""

    OPEN = "open"
    BLACK_1 = "black_1"
    BLACK_2 = "black_2"
    BLACK_3 = "black_3"
    WHITE_1 = "white_1"
    WHITE_2 = "white_2"
    WHITE_3 = "white_3"


class DrumPad(Enum):
    """Drum lanes. Orange is only used by 5-lane kits."""

    KICK = "kick"
    RED = "red"
    YELLOW = "yellow"
    BLUE = "blue"
    ORANGE = "orange"
    GREEN = "green"


class DrumKit(Enum):
    """The kind of kit a drum track was charted for."""

    FOUR_LANE = "four_lane"
    FOUR_LANE_PRO = "four_lane_pro"
    FIVE_LANE = "five_lane"


class NoteFlag(Flag):
    """Modifiers on a fretted note, exactly as charted.

    ``FLIP`` comes from ``.chart`` files and inverts the natural strum or HOPO
    state. ``FORCE_HOPO`` and ``FORCE_STRUM`` come from MIDI and set it
    outright. ``chartography.analysis.hopo.resolve`` works out the result.
    """

    NONE = 0
    FLIP = auto()
    FORCE_HOPO = auto()
    FORCE_STRUM = auto()
    TAP = auto()


class DrumFlag(Flag):
    """Modifiers on a single drum pad hit.

    ``DISCO_FLIP`` is set on red and yellow in sections where pro drums swap
    them. The pads themselves are kept as charted: see ``DrumNote.played``.
    """

    NONE = 0
    CYMBAL = auto()
    ACCENT = auto()
    GHOST = auto()
    DOUBLE_KICK = auto()
    FLAM = auto()
    DISCO_FLIP = auto()


class NoteKind(Enum):
    """How a fretted note is played, after all modifiers are applied."""

    STRUM = "strum"
    HOPO = "hopo"
    TAP = "tap"


class PhraseKind(Enum):
    """Meaning of a phrase on an instrument or vocal track."""

    STAR_POWER = "star_power"
    SOLO = "solo"
    DRUM_ACTIVATION = "drum_activation"
    ROLL_SINGLE = "roll_single"
    ROLL_DOUBLE = "roll_double"
    TREMOLO = "tremolo"
    TRILL = "trill"
    BIG_ROCK_ENDING = "big_rock_ending"
    VERSUS_PLAYER_1 = "versus_player_1"
    VERSUS_PLAYER_2 = "versus_player_2"
    LYRICS = "lyrics"
