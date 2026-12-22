"""Finding mistakes in a song folder: its files, images and ``song.ini``.

Apart from the checks on background images, these are ported from scan-chart by
Geomitron (https://github.com/Geomitron/scan-chart, MIT licence), which is behind
the chart checker in Bridge. Its issues keep the same names here, written with
hyphens: ``noAlbumArt`` is ``no-album-art``.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Iterator
from os import PathLike
from pathlib import Path
from typing import Final

from chartography.analysis._images import image_size
from chartography.analysis.validation import has_vocals, validate
from chartography.errors import ChartParseError, Diagnostic, Severity
from chartography.io import choose_chart, load
from chartography.io.text import decode_text
from chartography.model import Instrument, Song

_ERROR, _WARNING, _INFO = Severity.ERROR, Severity.WARNING, Severity.INFO

# Bridge insists on fixing the errors.
_SEVERITIES: Final = {
    "no-chart": _ERROR,
    "invalid-chart": _ERROR,
    "bad-chart": _ERROR,
    "multiple-chart": _WARNING,
    "no-metadata": _ERROR,
    "invalid-metadata": _ERROR,
    "invalid-ini": _WARNING,
    "multiple-ini-files": _WARNING,
    "bad-ini-line": _WARNING,
    "missing-value": _INFO,  # An error for the name, artist and charter.
    "invalid-value": _WARNING,
    "extra-value": _INFO,
    "no-audio": _ERROR,
    "invalid-audio": _WARNING,
    "multiple-audio": _WARNING,
    "no-album-art": _INFO,
    "bad-album-art": _WARNING,
    "album-art-size": _INFO,
    "multiple-album-art": _WARNING,
    "bad-video": _INFO,
    "multiple-video": _WARNING,
    # Our own.
    "background-size": _INFO,  # The same as for album art.
    "bad-background": _WARNING,
}

BACKGROUND_SIZES: Final = {(1280, 720): "720p", (1920, 1080): "1080p", (2560, 1440): "1440p"}
"""Sizes a background image may have."""

_ALBUM_SIZES: Final = ((500, 500), (512, 512))
_ALBUM_NAMES: Final = ("album.jpg", "album.jpeg", "album.png")
_BACKGROUND: Final = re.compile(r"background\d*\.(png|jpe?g|bmp|gif|webp)", re.IGNORECASE)
_AUDIO_TYPES: Final = (".ogg", ".mp3", ".wav", ".opus")
_AUDIO_NAMES: Final = frozenset(
    "song guitar bass rhythm keys vocals vocals_1 vocals_2 drums drums_1 drums_2 drums_3 drums_4 "
    "crowd preview".split()
)
_VIDEO_TYPES: Final = (".mp4", ".avi", ".webm", ".vp8", ".ogv", ".mpeg")
_WINDOWS_VIDEO_TYPES: Final = (".mp4", ".avi", ".mpeg")

_REQUIRED: Final = ("name", "artist", "album", "genre", "year", "charter")
_MUST_HAVE: Final = ("name", "artist", "charter")
_INTEGERS: Final = (
    "song_length diff_band diff_guitar diff_guitar_coop diff_rhythm diff_bass diff_drums "
    "diff_drums_real diff_keys diff_guitarghl diff_guitar_coop_ghl diff_rhythm_ghl diff_bassghl "
    "diff_vocals preview_start_time album_track playlist_track delay hopo_frequency "
    "multiplier_note sustain_cutoff_threshold chord_snap_threshold video_start_time"
).split()
_OLD_NAMES: Final = {
    "charter": "frets",
    "album_track": "track",
    "hopo_frequency": "hopofreq",
    "multiplier_note": "star_power_note",
}
_DIFFICULTY_KEYS: Final = {
    "diff_guitar": Instrument.GUITAR,
    "diff_guitar_coop": Instrument.COOP_GUITAR,
    "diff_rhythm": Instrument.RHYTHM,
    "diff_bass": Instrument.BASS,
    "diff_drums": Instrument.DRUMS,
    "diff_keys": Instrument.KEYS,
    "diff_guitarghl": Instrument.GHL_GUITAR,
    "diff_guitar_coop_ghl": Instrument.GHL_COOP_GUITAR,
    "diff_rhythm_ghl": Instrument.GHL_RHYTHM,
    "diff_bassghl": Instrument.GHL_BASS,
}
_NUMBER: Final = re.compile(r"\s*[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?", re.IGNORECASE)
_TAG: Final = re.compile(r"</?[a-zA-Z][^<>]*>")


def validate_folder(folder: str | PathLike[str]) -> list[Diagnostic]:
    """Check everything in a song folder: its files, ``song.ini`` and chart.

    Runs every check in Bridge's chart checker, and includes the results of
    ``validate`` and any problems from loading the chart. On top of those, any
    background image must be exactly 720p, 1080p or 1440p. That covers
    ``background.png`` and numbered ones such as ``background2.jpg``.

    Severities have the same meaning as for ``validate``. Whether audio can be
    played is not checked, only the names of the files.

    Args:
        folder: Song folder.

    Returns:
        Problems with files first, then those in the chart in tick order. For
        problems with a file, ``source`` is its name.

    Raises:
        NotADirectoryError: If ``folder`` is not a folder.

    Example:
        >>> for problem in validate_folder("Songs/Example"):  # doctest: +SKIP
        ...     print(problem.severity.name, problem.source, problem.message)
        INFO background.png Image is 1920x1200, and should be 720p, 1080p or 1440p
    """
    folder = Path(folder)
    if not folder.is_dir():
        raise NotADirectoryError(f"not a folder: {folder}")
    names = sorted(entry.name for entry in os.scandir(folder) if entry.is_file())
    found = list(_check_chart_files(names))
    values, problems = _read_ini(folder, names)
    found += problems

    song = None
    chosen = choose_chart(names)
    if chosen is not None:
        try:
            song = load(folder / chosen)
        except ChartParseError as error:
            found.append(_problem("bad-chart", str(error), chosen))
    if values is not None:
        found += _check_values(values, song)
    found += _check_album_art(folder, names)
    found += _check_backgrounds(folder, names)
    found += _check_audio(names)
    found += _check_video(names)
    if song is not None:
        chart = song.diagnostics + validate(song)
        # The checks on song.ini say more about missing values.
        chart = [problem for problem in chart if problem.code != "missing-metadata"]
        found += sorted(chart, key=lambda item: -1 if item.tick is None else item.tick)
    return found


def _problem(
    code: str, message: str, source: str | None = None, severity: Severity | None = None
) -> Diagnostic:
    return Diagnostic(severity or _SEVERITIES[code], code, message, source=source)


def ini_files(names: Iterable[str]) -> list[str]:
    """The ``.ini`` files that could hold a song's information.

    Windows keeps folder settings in a hidden ``desktop.ini``, which is left out.

    Args:
        names: File names in a song folder.

    Returns:
        The names of ``.ini`` files, without ``desktop.ini``.

    Example:
        >>> ini_files(["song.ini", "desktop.ini", "notes.chart"])
        ['song.ini']
    """
    return [n for n in names if n.lower().endswith(".ini") and n.lower() != "desktop.ini"]


def _with_types(names: list[str], types: tuple[str, ...]) -> list[str]:
    return [name for name in names if name.lower().endswith(types)]


# --- Charts


def _check_chart_files(names: list[str]) -> Iterator[Diagnostic]:
    charts = _with_types(names, (".chart", ".mid"))
    if not charts:
        yield _problem("no-chart", 'There is no "notes.chart" or "notes.mid"')
    for name in charts:
        if name not in ("notes.chart", "notes.mid"):
            wanted = "notes" + os.path.splitext(name)[1].lower()
            yield _problem("invalid-chart", f'Chart is not named "{wanted}"', name)
    if len(charts) > 1:
        yield _problem("multiple-chart", f"There are {len(charts)} charts: {', '.join(charts)}")


# --- song.ini


def _read_ini(folder: Path, names: list[str]) -> tuple[dict[str, str] | None, list[Diagnostic]]:
    """Read the values in ``song.ini``, along with problems in finding them."""
    found = []
    files = ini_files(names)
    for name in files:
        if name != "song.ini":
            found.append(_problem("invalid-ini", 'File is not named "song.ini"', name))
    if len(files) > 1:
        message = f"There are {len(files)} .ini files: {', '.join(files)}"
        found.append(_problem("multiple-ini-files", message))
    if not files:
        found.append(_problem("no-metadata", 'There is no "song.ini"'))
        return None, found

    name = "song.ini" if "song.ini" in files else files[-1]
    sections: dict[str, dict[str, str]] = {}
    current = sections.setdefault("", {})
    bad = []
    for line in decode_text((folder / name).read_bytes()).splitlines():
        line = line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("["):
            if line.endswith("]") and len(line) > 2:
                current = sections.setdefault(line[1:-1].strip(), {})
            else:
                bad.append(line)
        elif "=" in line:
            key, _, value = line.partition("=")
            current[key.strip()] = value.strip()
        else:
            bad.append(line)
    for line in bad[-5:]:
        found.append(_problem("bad-ini-line", f'Line could not be read: "{line[:200]}"', name))
    values = next((sections[key] for key in ("song", "Song", "SONG") if key in sections), None)
    if values is None:
        found.append(_problem("invalid-metadata", 'There is no "[song]" section', name))
    return values, found


def _text(values: dict[str, str], key: str) -> str:
    """Get a text value. Some tools write 0 or -1 for a missing one."""
    for name in (key, _OLD_NAMES.get(key, key)):
        value = values.get(name, "")
        if value not in ("", "0", "-1"):
            return _TAG.sub("", value)
    return ""


def _number(values: dict[str, str], key: str) -> float | None:
    """Get a number, or ``None`` if it is missing. -1 also means missing."""
    for name in (key, _OLD_NAMES.get(key, key)):
        match = _NUMBER.match(values.get(name, ""))
        if match and float(match[0]) != -1:
            return float(match[0])
    return None


def _check_values(values: dict[str, str], song: Song | None) -> Iterator[Diagnostic]:
    source = "song.ini"
    for key in _INTEGERS:
        number = _number(values, key)
        if number is not None and not number.is_integer():
            yield _problem("invalid-value", f'"{key}" is not a whole number: {number:g}', source)
    for key in _REQUIRED:
        if not _text(values, key):
            severity = _ERROR if key in _MUST_HAVE else None
            yield _problem("missing-value", f'"{key}" is missing', source, severity)
    star_power = _number(values, "multiplier_note")
    if star_power is not None and star_power not in (0, 103, 116):
        message = f'"multiplier_note" is {star_power:g}, and should be 103 or 116'
        yield _problem("invalid-value", message, source)
    if all(
        values.get(key, "").lower() in ("true", "1") for key in ("pro_drums", "five_lane_drums")
    ):
        message = '"pro_drums" and "five_lane_drums" cannot both be on'
        yield _problem("invalid-value", message, source)

    if song is None:
        return
    charted = {key.instrument for key in song.tracks}
    ratings = [(key, instrument in charted) for key, instrument in _DIFFICULTY_KEYS.items()]
    ratings.append(("diff_vocals", has_vocals(song)))
    for key, is_charted in ratings:
        rated = _number(values, key) is not None
        if is_charted and not rated:
            yield _problem("missing-value", f'"{key}" is missing', source)
        elif rated and not is_charted:
            message = f'"{key}" is set, but that instrument is not charted'
            yield _problem("extra-value", message, source)


# --- Images, audio and video


def _check_album_art(folder: Path, names: list[str]) -> Iterator[Diagnostic]:
    files = [name for name in names if name in _ALBUM_NAMES]
    if not files:
        yield _problem("no-album-art", "There is no album art")
        return
    if len(files) > 1:
        yield _problem("multiple-album-art", f"There is more than one: {', '.join(files)}")
    size = image_size(folder / files[-1])
    if size is None:
        yield _problem("bad-album-art", "Image could not be read", files[-1])
    elif size not in _ALBUM_SIZES:
        message = f"Image is {size[0]}x{size[1]}, and should be 512x512"
        yield _problem("album-art-size", message, files[-1])


def _check_backgrounds(folder: Path, names: list[str]) -> Iterator[Diagnostic]:
    wanted = "720p, 1080p or 1440p"
    for name in names:
        if not _BACKGROUND.fullmatch(name):
            continue
        size = image_size(folder / name)
        if size is None:
            message = "Image could not be read as a PNG or JPEG"
            yield _problem("bad-background", message, name)
        elif size not in BACKGROUND_SIZES:
            message = f"Image is {size[0]}x{size[1]}, and should be {wanted}"
            yield _problem("background-size", message, name)


def _check_audio(names: list[str]) -> Iterator[Diagnostic]:
    stems = []
    for name in _with_types(names, _AUDIO_TYPES):
        stem, extension = os.path.splitext(name)
        if stem in _AUDIO_NAMES and extension in _AUDIO_TYPES:
            stems.append(stem)
        else:
            yield _problem("invalid-audio", "File does not have the name of an audio stem", name)
    repeated = sorted({stem for stem in stems if stems.count(stem) > 1})
    if repeated:
        message = f"There is more than one file for: {', '.join(repeated)}"
        yield _problem("multiple-audio", message)
    if not set(stems) - {"preview", "crowd"}:
        yield _problem("no-audio", "There is no audio")


def _check_video(names: list[str]) -> Iterator[Diagnostic]:
    files = [name for name in names if name.startswith("video.") and name[5:] in _VIDEO_TYPES]
    for name in files:
        if name[5:] in _WINDOWS_VIDEO_TYPES:
            message = "Video does not work on Linux, and should be converted to .webm"
            yield _problem("bad-video", message, name)
    if len(files) > 1:
        yield _problem("multiple-video", f"There is more than one: {', '.join(files)}")
