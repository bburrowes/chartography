"""Colours and sizes for chart images."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True, slots=True)
class Theme:
    """Appearance of a chart image. Colours are hex strings, sizes are pixels.

    Attributes:
        background: Page colour.
        text: Colour of labels.
        lane_line: Colour of lane lines.
        beat_line: Colour of beat lines.
        measure_line: Colour of measure lines.
        green: Green notes.
        red: Red notes.
        yellow: Yellow notes.
        blue: Blue notes.
        orange: Orange notes and kicks.
        open_note: Open notes.
        black_fret: Upper row on 6-fret instruments.
        white_fret: Lower row on 6-fret instruments.
        star_power_phrase: Shading for star power phrases.
        activation: Shading for activations.
        solo: Shading for solos.
        beat_width: Width of a quarter note.
        lane_height: Distance between lanes.
        row_gap: Space between rows, which holds labels.
        margin: Space around the page.
        max_page_height: Height at which a new page starts.

    Example:
        >>> Theme(background="#101010", beat_width=80).beat_width
        80
    """

    background: str = "#ffffff"
    text: str = "#202020"
    lane_line: str = "#b0b0b0"
    beat_line: str = "#d8d8d8"
    measure_line: str = "#404040"
    green: str = "#1fa34a"
    red: str = "#d93434"
    yellow: str = "#e6c21f"
    blue: str = "#2f6fdb"
    orange: str = "#ee8a1d"
    open_note: str = "#8a3fc4"
    black_fret: str = "#303030"
    white_fret: str = "#f4f4f4"
    star_power_phrase: str = "#a8e6b0"
    activation: str = "#a9cdf7"
    solo: str = "#dcdcdc"
    beat_width: int = 60
    lane_height: int = 14
    row_gap: int = 48
    margin: int = 32
    max_page_height: int = 16_000


DEFAULT_THEME: Final = Theme()
"""Light theme with green phrases, blue activations and grey solos."""
