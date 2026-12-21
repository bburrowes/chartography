"""Reader for ``song.ini`` files."""

from __future__ import annotations

import re
from types import MappingProxyType
from typing import Final

from chartography.io.text import decode_text
from chartography.model import Instrument, Metadata

# Lines left over from multi-line values can contain "=", but not a plain key.
_LINE: Final = re.compile(r"\s*([A-Za-z][\w ./-]*?)\s*=\s*(.*?)\s*")

_DIFFICULTY_KEYS: Final = MappingProxyType(
    {
        "diff_guitar": Instrument.GUITAR,
        "diff_guitar_coop": Instrument.COOP_GUITAR,
        "diff_bass": Instrument.BASS,
        "diff_rhythm": Instrument.RHYTHM,
        "diff_keys": Instrument.KEYS,
        "diff_guitarghl": Instrument.GHL_GUITAR,
        "diff_guitar_coop_ghl": Instrument.GHL_COOP_GUITAR,
        "diff_bassghl": Instrument.GHL_BASS,
        "diff_rhythm_ghl": Instrument.GHL_RHYTHM,
        "diff_drums": Instrument.DRUMS,
        "diff_vocals": Instrument.VOCALS,
        "diff_vocals_harm": Instrument.HARMONY_1,
    }
)


def _to_int(text: str | None) -> int | None:
    """Read a whole number, or give ``None`` if there is not one."""
    try:
        return int(float(text or ""))
    except (ValueError, OverflowError):
        return None


def _to_bool(text: str | None) -> bool | None:
    """Read a true or false value, or give ``None`` if it is neither."""
    return {"true": True, "1": True, "false": False, "0": False}.get((text or "").lower())


def _positive(number: int | None) -> int | None:
    """Drop numbers that mean a setting is not set."""
    return number if number is not None and number > 0 else None


def read_ini(data: bytes) -> Metadata:
    r"""Read the contents of a ``song.ini`` file.

    Real files contain damaged headers and values that run over several lines,
    so lines that cannot be understood are skipped instead of raising.

    Args:
        data: Complete contents of the file.

    Returns:
        The song's metadata, with every key also kept in ``raw``.

    Example:
        >>> read_ini(b"[song]\nname = Example").name
        'Example'
    """
    raw = {}
    for line in decode_text(data).splitlines():
        match = _LINE.fullmatch(line)
        if match:
            raw[match[1].lower()] = match[2]

    difficulties = {}
    for key, instrument in _DIFFICULTY_KEYS.items():
        rating = _to_int(raw.get(key))
        if rating is not None and rating >= 0:  # -1 means there is no rating.
            difficulties[instrument] = rating

    preview = _to_int(raw.get("preview_start_time"))
    star_power = _to_int(raw.get("multiplier_note") or raw.get("star_power_note"))
    cutoff = _to_int(raw.get("sustain_cutoff_threshold"))
    return Metadata(
        name=raw.get("name", ""),
        artist=raw.get("artist", ""),
        album=raw.get("album", ""),
        genre=raw.get("genre", ""),
        year=raw.get("year", ""),
        charter=raw.get("charter") or raw.get("frets", ""),
        length_ms=_positive(_to_int(raw.get("song_length"))),
        preview_start_ms=preview if preview is not None and preview >= 0 else None,
        delay_ms=_to_int(raw.get("delay")) or 0,
        difficulties=difficulties,
        hopo_frequency=_positive(_to_int(raw.get("hopo_frequency"))),
        eighth_note_hopo=_to_bool(raw.get("eighthnote_hopo")),
        sustain_cutoff=cutoff if cutoff is not None and cutoff >= 0 else None,
        multiplier_note=star_power if star_power in (103, 116) else None,
        pro_drums=_to_bool(raw.get("pro_drums")),
        five_lane_drums=_to_bool(raw.get("five_lane_drums")),
        raw=raw,
    )
