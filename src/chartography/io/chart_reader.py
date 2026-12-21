"""Reader for the text-based ``.chart`` format."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Final

from chartography.errors import ChartParseError, Severity
from chartography.io import _chart_codes as codes
from chartography.io._common import (
    Problems,
    add_disco_flip,
    add_global_text,
    fix_held_lanes,
    fix_held_pads,
    fix_overlaps,
    hopo_threshold,
    without_brackets,
)
from chartography.io.text import decode_text
from chartography.model import (
    Anchor,
    AnyTrack,
    DrumFlag,
    DrumKit,
    DrumNote,
    DrumPad,
    Fret,
    FretNote,
    GHLFret,
    Instrument,
    InstrumentFamily,
    Lyric,
    Metadata,
    NoteFlag,
    Phrase,
    PhraseKind,
    RawEvent,
    Song,
    TempoChange,
    TempoMap,
    TextEvent,
    TimeSignature,
    Track,
    TrackKey,
)

_KNOWN_SECTIONS: Final = {"Song", "SyncTrack", "Events", *codes.TRACK_SECTIONS}

_Lines = list[tuple[str, str]]


@dataclass(slots=True)
class _TrackEvents:
    """Events from an instrument section, sorted by kind but not interpreted."""

    notes: dict[int, dict[int, int]]  # tick -> note type -> length
    phrases: list[tuple[int, int, int]]  # tick, phrase type, length
    texts: list[TextEvent]
    extras: list[RawEvent]


def read_chart(
    data: bytes,
    *,
    metadata: Metadata | None = None,
    tracks: Collection[TrackKey] | None = None,
) -> Song:
    r"""Read the contents of a ``.chart`` file.

    Most callers should use ``chartography.load``, which also finds and reads
    ``song.ini``.

    Args:
        data: Complete contents of the file.
        metadata: Metadata from ``song.ini``. It takes priority over the
            ``[Song]`` section and can change how notes are read.
        tracks: Only read these tracks. Reads all of them by default.

    Returns:
        The loaded song.

    Raises:
        ChartParseError: If there is no usable resolution or the file is not a
            chart.

    Example:
        >>> chart = b"[Song]\n{\nResolution = 192\n}\n[ExpertSingle]\n{\n0 = N 0 96\n}"
        >>> song = read_chart(chart)
        >>> [len(track.notes) for track in song.tracks.values()]
        [1]
    """
    problems = Problems()
    sections = _split_sections(decode_text(data), problems)
    header = _header(sections)
    metadata = _merge_metadata(header, metadata)

    song_extras: list[RawEvent] = []
    song = Song(
        metadata=metadata,
        tempo_map=_read_sync_track(
            _resolution(header), sections.get("SyncTrack", []), song_extras, problems
        ),
        extras=song_extras,
    )
    _read_global_events(sections.get("Events", []), song, problems)

    wanted = {
        name: key
        for name, key in codes.TRACK_SECTIONS.items()
        if name in sections and (tracks is None or key in tracks)
    }
    kit = None
    if any(key.instrument is Instrument.DRUMS for key in wanted.values()):
        kit = _drum_kit(metadata, sections)
    for name, key in wanted.items():
        track = _read_track(name, key, sections[name], song, kit, problems)
        if track.notes or track.phrases or track.events or track.extras:
            song.tracks[key] = track

    if tracks is None:
        for name in sections.keys() - _KNOWN_SECTIONS:
            problems.add(
                "unknown-section", "Section is not supported", source=name, severity=Severity.INFO
            )
            song.extras += (
                RawEvent(tick, name, kind, tuple(values.split()))
                for tick, kind, values in _events(name, sections[name], problems)
            )
    song.diagnostics += problems.diagnostics()
    return song


def read_chart_metadata(data: bytes, metadata: Metadata | None = None) -> Metadata:
    r"""Read only the ``[Song]`` section of a ``.chart`` file.

    Args:
        data: Contents of the file, at least to the end of that section.
        metadata: Metadata from ``song.ini``, which takes priority.

    Returns:
        The combined metadata.

    Raises:
        ChartParseError: If there is no ``[Song]`` section.

    Example:
        >>> read_chart_metadata(b'[Song]\n{\nName = "Example"\n}').name
        'Example'
    """
    return _merge_metadata(_header(_split_sections(decode_text(data), Problems())), metadata)


def _header(sections: Mapping[str, _Lines]) -> dict[str, str]:
    """Get the values in the ``[Song]`` section."""
    if "Song" not in sections:
        raise ChartParseError("not a .chart file: there is no [Song] section")
    return {key: _unquote(value) for key, value in sections["Song"]}


def _split_sections(text: str, problems: Problems) -> dict[str, _Lines]:
    """Group the ``key = value`` lines by section."""
    sections: dict[str, _Lines] = {}
    current: _Lines | None = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line in ("{", "}"):
            continue
        if line[0] == "[" and line[-1] == "]":
            name = line[1:-1]
            if name in sections:
                problems.add("duplicate-section", "Section appears more than once", source=name)
            current = sections.setdefault(name, [])
            continue
        key, equals, value = line.partition("=")
        if equals and current is not None:
            current.append((key.rstrip(), value.lstrip()))
    return sections


def _unquote(text: str) -> str:
    """Remove one pair of surrounding quotes. Quotes inside are kept."""
    text = text.strip()
    return text[1:-1] if len(text) >= 2 and text[0] == text[-1] == '"' else text


def _resolution(header: Mapping[str, str]) -> int:
    """Read the resolution, without which nothing can be timed."""
    text = header.get("Resolution", "")
    try:
        resolution = int(float(text))
    except (ValueError, OverflowError):
        resolution = 0
    if resolution <= 0:
        raise ChartParseError(f"the chart has no usable resolution (found {text!r})")
    return resolution


def _milliseconds(text: str | None) -> int | None:
    """Convert a number of seconds to milliseconds."""
    try:
        return round(float(text or "") * 1000)
    except (ValueError, OverflowError):
        return None


def _merge_metadata(header: Mapping[str, str], ini: Metadata | None) -> Metadata:
    """Fill the gaps in ``song.ini`` from the ``[Song]`` section."""
    ini = ini or Metadata()
    return replace(
        ini,
        name=ini.name or header.get("Name", ""),
        artist=ini.artist or header.get("Artist", ""),
        album=ini.album or header.get("Album", ""),
        genre=ini.genre or header.get("Genre", ""),
        # Older tools expect the year to be written as ", 2002".
        year=ini.year or header.get("Year", "").lstrip(", "),
        charter=ini.charter or header.get("Charter", ""),
        length_ms=ini.length_ms or _milliseconds(header.get("Length")) or None,
        preview_start_ms=(
            _milliseconds(header.get("PreviewStart"))
            if ini.preview_start_ms is None
            else ini.preview_start_ms
        ),
        # Both values make notes later relative to the audio.
        delay_ms=(ini.delay_ms if "delay" in ini.raw else _milliseconds(header.get("Offset")) or 0),
        difficulties=dict(ini.difficulties),
        raw={**header, **ini.raw},
    )


def _events(source: str, lines: _Lines, problems: Problems) -> Iterator[tuple[int, str, str]]:
    """Yield the tick, type code and remaining text of each event."""
    for key, value in lines:
        kind, _, rest = value.partition(" ")
        try:
            tick = int(key)
        except ValueError:
            tick = -1
        if tick < 0 or not kind:
            problems.add("bad-line", "Line could not be read", source=source)
            continue
        yield tick, kind, rest.strip()


def _integers(text: str) -> list[int] | None:
    """Read space-separated whole numbers, or give ``None`` if any is not one."""
    try:
        return [int(part) for part in text.split()]
    except ValueError:
        return None


def _read_sync_track(
    resolution: int, lines: _Lines, extras: list[RawEvent], problems: Problems
) -> TempoMap:
    tempos, signatures, anchors = [], [], []
    for tick, kind, rest in _events("SyncTrack", lines, problems):
        match kind, _integers(rest):
            case "B", [bpm, *_] if bpm > 0:
                tempos.append(TempoChange(tick, bpm / 1000))
            case "TS", [numerator] if numerator > 0:
                signatures.append(TimeSignature(tick, numerator))
            case "TS", [numerator, exponent, *_] if numerator > 0 and 0 <= exponent <= 16:
                signatures.append(TimeSignature(tick, numerator, 2**exponent))
            case "A", [microseconds, *_]:
                anchors.append(Anchor(tick, microseconds))
            case _:
                extras.append(RawEvent(tick, "SyncTrack", kind, tuple(rest.split())))
                problems.add(
                    "unknown-event", f"Unusable {kind} event", source="SyncTrack", tick=tick
                )
    return TempoMap(
        resolution,
        tuple(sorted(tempos, key=lambda item: item.tick)),
        tuple(sorted(signatures, key=lambda item: item.tick)),
        tuple(sorted(anchors, key=lambda item: item.tick)),
    )


def _read_global_events(lines: _Lines, song: Song, problems: Problems) -> None:
    for tick, kind, rest in _events("Events", lines, problems):
        if kind != "E":
            song.extras.append(RawEvent(tick, "Events", kind, tuple(rest.split())))
            continue
        text = without_brackets(_unquote(rest))
        if text.startswith("lyric "):
            song.lyric_events.append(Lyric(tick, text[len("lyric ") :]))
        else:
            add_global_text(song, tick, text)
    song.sections.sort(key=lambda item: item.tick)
    song.lyric_events.sort(key=lambda item: item.tick)
    song.events.sort(key=lambda item: item.tick)


def _drum_kit(metadata: Metadata, sections: Mapping[str, _Lines]) -> DrumKit:
    """Work out the kit from ``song.ini``, or from the notes of all difficulties."""
    if metadata.five_lane_drums:
        return DrumKit.FIVE_LANE
    if metadata.pro_drums:
        return DrumKit.FOUR_LANE_PRO
    five_lane = False
    for name, key in codes.TRACK_SECTIONS.items():
        if key.instrument is not Instrument.DRUMS:
            continue
        for _, value in sections.get(name, []):
            parts = value.split()
            if parts[:1] != ["N"] or len(parts) < 3:
                continue
            if parts[1] in ("66", "67", "68"):
                return DrumKit.FOUR_LANE_PRO
            five_lane |= parts[1] == "5"
    return DrumKit.FIVE_LANE if five_lane else DrumKit.FOUR_LANE


def _collect(name: str, lines: _Lines, problems: Problems) -> _TrackEvents:
    """Sort the lines of an instrument section by kind."""
    notes: dict[int, dict[int, int]] = defaultdict(dict)
    found = _TrackEvents(notes, [], [], [])
    for tick, kind, rest in _events(name, lines, problems):
        if kind == "E":
            found.texts.append(TextEvent(tick, without_brackets(_unquote(rest))))
            continue
        numbers = _integers(rest) if kind in ("N", "S") else None
        if numbers is None or len(numbers) != 2 or numbers[1] < 0:
            found.extras.append(RawEvent(tick, name, kind, tuple(rest.split())))
            problems.add("unknown-event", f"Unusable {kind} event", source=name, tick=tick)
        elif kind == "S":
            found.phrases.append((tick, numbers[0], numbers[1]))
        else:
            code, length = numbers
            here = notes[tick]
            if code in here:
                problems.add("duplicate-note", "Note is repeated", source=name, tick=tick)
            here[code] = max(length, here.get(code, 0))
    found.notes = dict(sorted(notes.items()))
    found.texts.sort(key=lambda item: item.tick)
    return found


def _read_track(
    name: str,
    key: TrackKey,
    lines: _Lines,
    song: Song,
    kit: DrumKit | None,
    problems: Problems,
) -> AnyTrack:
    found = _collect(name, lines, problems)
    solos, texts = _solos(found, name, problems)
    is_drums = key.instrument is Instrument.DRUMS
    phrases = solos + _phrases(
        found, codes.DRUM_PHRASES if is_drums else codes.FRET_PHRASES, name, problems
    )
    phrases = fix_overlaps(phrases, name, problems)

    if is_drums and kit is not None:
        notes = fix_held_pads(_drum_notes(found, kit, name, problems))
        if kit is DrumKit.FOUR_LANE_PRO:
            notes = add_disco_flip(notes, texts, None)
        return Track[DrumNote](
            key,
            notes,
            phrases,
            texts,
            found.extras,
            drum_kit=kit,
        )
    resolution = song.tempo_map.resolution
    lanes: Mapping[int, Fret | GHLFret] = codes.FRET_NOTES
    if key.instrument.family is InstrumentFamily.SIX_FRET:
        lanes = codes.GHL_NOTES
    return Track[FretNote](
        key,
        _fret_notes(found, lanes, name, problems),
        phrases,
        texts,
        found.extras,
        hopo_threshold=hopo_threshold(song.metadata, resolution, default=65 * resolution // 192),
    )


def _keep_unused(
    found: _TrackEvents,
    tick: int,
    unused: Iterable[tuple[int, int]],
    modifiers: Collection[int],
    name: str,
    problems: Problems,
) -> None:
    """Keep note events that had no effect, and say why."""
    for code, length in unused:
        found.extras.append(RawEvent(tick, name, "N", (str(code), str(length))))
        if code in modifiers:
            problem = ("orphan-modifier", f"Modifier {code} has no note to change")
        else:
            problem = ("unknown-note", f"Unknown note type {code}")
        problems.add(*problem, source=name, tick=tick)


def _fret_notes(
    found: _TrackEvents, lanes: Mapping[int, Fret | GHLFret], name: str, problems: Problems
) -> list[FretNote]:
    notes = []
    for tick, here in found.notes.items():
        played = tuple((lanes[code], length) for code, length in here.items() if code in lanes)
        flags = NoteFlag.NONE
        for code, flag in codes.FRET_MODIFIERS.items():
            if code in here:
                flags |= flag
        if played:
            notes.append(FretNote(tick, played, flags))
        if not played or any(c not in lanes and c not in codes.FRET_MODIFIERS for c in here):
            unused = [
                item
                for item in here.items()
                if item[0] not in lanes and not (played and item[0] in codes.FRET_MODIFIERS)
            ]
            _keep_unused(found, tick, unused, codes.FRET_MODIFIERS, name, problems)
    notes, overlaps = fix_held_lanes(notes)
    for tick in overlaps:
        problems.add(
            "overlapping-sustain", "Lane is played while it is held", source=name, tick=tick
        )
    return notes


def _drum_notes(found: _TrackEvents, kit: DrumKit, name: str, problems: Problems) -> list[DrumNote]:
    lanes = codes.FIVE_LANE_NOTES if kit is DrumKit.FIVE_LANE else codes.FOUR_LANE_NOTES
    notes = []
    for tick, here in found.notes.items():
        if 5 in here and 5 not in lanes:
            here = _fold_fifth_lane(here, tick, name, problems)
        pads: list[tuple[DrumPad, int, DrumFlag]] = []
        used = set()
        for code, length in here.items():
            if code == codes.DOUBLE_KICK_NOTE:
                pads.append((DrumPad.KICK, length, DrumFlag.DOUBLE_KICK))
                used.add(code)
            elif code in lanes:
                flags = DrumFlag.NONE
                for modifier in here:
                    lane, flag = codes.DRUM_MODIFIERS.get(modifier, (None, DrumFlag.NONE))
                    if lane == code:
                        flags |= flag
                        used.add(modifier)
                if kit is DrumKit.FIVE_LANE and lanes[code] in codes.FIVE_LANE_CYMBALS:
                    flags |= DrumFlag.CYMBAL
                pads.append((lanes[code], length, flags))
                used.add(code)
        if pads:
            notes.append(DrumNote(tick, tuple(pads)))
        if len(used) < len(here):
            unused = [item for item in here.items() if item[0] not in used]
            _keep_unused(found, tick, unused, codes.DRUM_MODIFIERS, name, problems)
    return notes


def _fold_fifth_lane(
    here: dict[int, int], tick: int, name: str, problems: Problems
) -> dict[int, int]:
    """Move a 5-lane green note to a free lane of a 4-lane kit: green, or else blue."""
    lane = next((lane for lane in (4, 3) if lane not in here), None)
    if lane is None:
        return here
    problems.add("five-lane-note", "5-lane note on a 4-lane kit was moved", source=name, tick=tick)
    return {lane if code == 5 else code: length for code, length in here.items()}


def _phrases(
    found: _TrackEvents, kinds: Mapping[int, PhraseKind], name: str, problems: Problems
) -> list[Phrase]:
    phrases = []
    for tick, code, length in found.phrases:
        kind = kinds.get(code)
        if kind is None:
            found.extras.append(RawEvent(tick, name, "S", (str(code), str(length))))
            problems.add("unknown-phrase", f"Unknown phrase type {code}", source=name, tick=tick)
            continue
        if kind is PhraseKind.DRUM_ACTIVATION:
            length += 1  # The end tick belongs to this kind of phrase.
        # A phrase with no length still applies to its own tick.
        phrases.append(Phrase(tick, max(length, 1), kind))
    return phrases


def _solos(
    found: _TrackEvents, name: str, problems: Problems
) -> tuple[list[Phrase], list[TextEvent]]:
    """Turn solo text events into phrases, and return the other text events."""
    solos: list[Phrase] = []
    others = []
    starts: list[int] = []
    for event in found.texts:
        if event.text == codes.SOLO_START:
            starts.append(event.tick)
        elif event.text != codes.SOLO_END:
            others.append(event)
        elif starts:
            # An end belongs to the most recent start, and notes on it count.
            start = starts.pop()
            solos.append(Phrase(start, event.tick - start + 1, PhraseKind.SOLO))
        else:
            problems.add("unmatched-solo", "Solo end has no start", source=name, tick=event.tick)
            others.append(event)
    for start in starts:
        problems.add("unmatched-solo", "Solo never ends", source=name, tick=start)
        others.append(TextEvent(start, codes.SOLO_START))
    others.sort(key=lambda item: item.tick)
    return solos, others
