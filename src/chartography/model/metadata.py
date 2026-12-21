"""Song information from ``song.ini`` and the ``[Song]`` section."""

from __future__ import annotations

from dataclasses import dataclass, field

from chartography.model.enums import Instrument


@dataclass(slots=True)
class Metadata:
    """Descriptive information and settings for a song.

    Values in ``song.ini`` take priority over those in a ``.chart`` file.

    Attributes:
        name: Song title.
        artist: Performing artist.
        album: Album title.
        genre: Genre.
        year: Year as text, because charts often hold more than a number.
        charter: Who made the chart. May contain colour markup.
        length_ms: Song length in milliseconds.
        preview_start_ms: Start of the menu preview in milliseconds.
        delay_ms: Audio delay in milliseconds.
        difficulties: Charter's difficulty rating for each instrument.
        hopo_frequency: Custom HOPO threshold in ticks.
        eighth_note_hopo: Whether eighth notes count as natural HOPOs.
        sustain_cutoff: Longest MIDI note in ticks that is not a sustain.
        multiplier_note: MIDI pitch that marks star power, 103 or 116. Also
            read from the ``star_power_note`` key.
        pro_drums: Whether drums are declared as 4-lane pro.
        five_lane_drums: Whether drums are declared as 5-lane.
        raw: Every key and value as read, with lowercase ``song.ini`` keys.

    Example:
        >>> Metadata(name="Example", artist="Someone").name
        'Example'
    """

    name: str = ""
    artist: str = ""
    album: str = ""
    genre: str = ""
    year: str = ""
    charter: str = ""
    length_ms: int | None = None
    preview_start_ms: int | None = None
    delay_ms: int = 0
    difficulties: dict[Instrument, int] = field(default_factory=dict)
    hopo_frequency: int | None = None
    eighth_note_hopo: bool | None = None
    sustain_cutoff: int | None = None
    multiplier_note: int | None = None
    pro_drums: bool | None = None
    five_lane_drums: bool | None = None
    raw: dict[str, str] = field(default_factory=dict)
