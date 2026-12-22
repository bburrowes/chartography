"""Changing the notes and text in ``.mid`` charts."""

from __future__ import annotations

import struct
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import Final

from chartography.edit._text import check_single_line
from chartography.edit.files import FileEdit
from chartography.errors import ChartError
from chartography.io import _find
from chartography.io._midi_file import _variable_length
from chartography.io.midi_reader import read_midi
from chartography.io.text import decode_text

_KINDS: Final = {1: "text", 2: "copyright", 4: "instrument", 5: "lyric", 6: "marker", 7: "cue"}
_CODES: Final = {name: code for code, name in _KINDS.items()}


@dataclass(frozen=True, slots=True)
class MidiText:
    """A text event in a MIDI chart.

    Attributes:
        track: Name of the MIDI track, such as ``EVENTS`` or ``PART VOCALS``.
        tick: Position.
        text: Text as written, with any square brackets.
        kind: ``text``, ``lyric``, ``marker``, ``cue``, ``copyright`` or
            ``instrument``. Charts use the first two.

    Example:
        >>> str(MidiText("EVENTS", 768, "[section Intro]"))
        "768 text '[section Intro]'"
    """

    track: str
    tick: int
    text: str
    kind: str = "text"

    def __str__(self) -> str:
        """Describe the event, without its track."""
        return f"{self.tick} {self.kind} {self.text!r}"


@dataclass(frozen=True, slots=True)
class MidiNote:
    """A note in a MIDI chart. Phrases and other markers are notes too.

    Attributes:
        track: Name of the MIDI track, such as ``PART GUITAR``.
        tick: Start of the note.
        length: Length in ticks, at least 1.
        pitch: What the note means, such as 96 for green on Expert guitar.
        velocity: How hard it is hit, from 1 to 127. Drums use this for dynamics.
        channel: MIDI channel from 0 to 15. Games ignore it.

    Example:
        >>> str(MidiNote("PART GUITAR", 768, 120, 96))
        '768 note 96, length 120, velocity 100'
    """

    track: str
    tick: int
    length: int
    pitch: int
    velocity: int = 100
    channel: int = 0

    def __str__(self) -> str:
        """Describe the note, without its track."""
        return f"{self.tick} note {self.pitch}, length {self.length}, velocity {self.velocity}"


MidiEvent = MidiText | MidiNote
"""What ``edit_midi`` can change."""


@dataclass(slots=True)
class _Raw:
    """Part of a track as stored, with its place among the others."""

    tick: int
    order: tuple[int, int]
    data: bytes


def edit_midi(
    path: str | PathLike[str],
    change: Callable[[MidiEvent], MidiEvent | Iterable[MidiEvent] | None] | None = None,
    *,
    add: Iterable[MidiEvent] = (),
) -> FileEdit:
    """Plan changes to the notes and text in a ``.mid`` chart.

    Tracks without changes stay exactly as they are. In the others, everything
    that is not changed keeps its place and contents. Tempo, time signatures,
    track names and SysEx events cannot be changed, but are kept.

    Args:
        path: Song folder or ``.mid`` file.
        change: Called with each ``MidiText`` and ``MidiNote``. Returns the event
            to keep it, a changed copy, several events to replace it with, or
            ``None`` to remove it. Events cannot move to another track. A note
            that starts but never ends has a length of 0, and can only be kept
            as it is or removed.
        add: New events, for tracks that already exist.

    Returns:
        The planned change. Call ``save`` on it to write it.

    Raises:
        FileNotFoundError: If the path does not exist or has no chart.
        ValueError: If the song uses a ``.chart`` file, or an event could not be
            written as asked. That includes notes of the same pitch that overlap,
            because MIDI cannot tell which of them ends first.
        ChartError: If the file is damaged.

    Example:
        >>> from dataclasses import replace
        >>> def tidy(event):
        ...     if isinstance(event, MidiText) and event.text.startswith("[section "):
        ...         return replace(event, text=event.text.replace("_", " "))
        ...     return event
        >>> edit = edit_midi("My pack/Example", tidy)  # doctest: +SKIP
        >>> edit.changes  # doctest: +SKIP
        ("[EVENTS] 768 text '[section Solo_1]' -> 768 text '[section Solo 1]'",)
    """
    path, _ = _find(Path(path))
    if path.suffix.lower() != ".mid":
        raise ValueError(f"not a .mid file, so use edit_chart: {path}")
    before = path.read_bytes()
    new: dict[str, list[MidiEvent]] = defaultdict(list)
    for event in add:
        _check(event, event.track)
        new[event.track].append(event)

    notes: list[str] = []
    start, chunks = _chunks(before)
    parts = [before[:start]]
    for chunk in chunks:
        raws, tail = _parse(chunk)
        name = _track_name(raws)
        found = len(notes)
        edited = _edit_track(name, raws, change, new.pop(name, []), notes)
        body = _encode(edited) + tail if len(notes) > found else chunk
        parts += [b"MTrk", len(body).to_bytes(4), body]
    if new:
        raise ValueError(f"the chart has no track called {next(iter(new))!r}")
    if not notes:
        return FileEdit(path, before, before)
    after = b"".join(parts)
    read_midi(after)  # Raises if the chart no longer loads.
    return FileEdit(path, before, after, tuple(notes))


# --- Reading


def _chunks(data: bytes) -> tuple[int, list[bytes]]:
    """Find where the header ends, and split the rest into tracks."""
    if data[:4] != b"MThd" or len(data) < 14:
        raise ChartError("not a MIDI file")
    start = position = 8 + int.from_bytes(data[4:8])
    chunks = []
    while position < len(data):
        length = int.from_bytes(data[position + 4 : position + 8])
        end = position + 8 + length
        if data[position : position + 4] != b"MTrk" or end > len(data):
            raise ChartError("the MIDI file is damaged, so it cannot be edited")
        chunks.append(data[position + 8 : end])
        position = end
    return start, chunks


def _parse(data: bytes) -> tuple[list[_Raw], bytes]:
    """Split a track into events, and return anything stored after its end."""
    raws: list[_Raw] = []
    position = tick = status = 0
    try:
        while True:
            delta, position = _variable_length(data, position)
            tick += delta
            start = position
            event = data[position]
            position += 1
            running = b""
            if event < 0x80:  # The status is left out if it is the same as before.
                if not status:
                    raise ValueError("data without a status")
                event, running = status, bytes([status])
                position -= 1
            if event in (0xF0, 0xF7, 0xFF):
                kind = data[position] if event == 0xFF else None
                length, position = _variable_length(data, position + (event == 0xFF))
                position += length
                if kind == 0x2F:
                    raws.append(_Raw(tick, (3, 0), data[start:position]))
                    return raws, data[position:]
            elif event > 0xF0:
                raise ValueError("unexpected event")
            else:
                status = event
                position += 1 if event >> 4 in (0xC, 0xD) else 2
            if position > len(data):
                raise ValueError("event is cut off")
            raws.append(_Raw(tick, (1, len(raws)), running + data[start:position]))
    except (IndexError, ValueError) as error:
        raise ChartError("the MIDI file is damaged, so it cannot be edited") from error


def _content(raw: _Raw) -> bytes:
    """Get what is inside a meta event."""
    _, start = _variable_length(raw.data, 2)
    return raw.data[start:]


def _track_name(raws: list[_Raw]) -> str:
    names = (decode_text(_content(r)).strip() for r in raws if r.data[:2] == b"\xff\x03")
    return next(names, "")


def _events(name: str, raws: list[_Raw]) -> list[tuple[MidiEvent, list[int]]]:
    """List the notes and texts of a track, with which raw events each is made of."""
    found: list[tuple[MidiEvent, list[int]]] = []
    playing: dict[tuple[int, int], list[int]] = defaultdict(list)
    for index, raw in enumerate(raws):
        status, first = raw.data[0], raw.data[1]
        if status == 0xFF and first in _KINDS:
            text = decode_text(_content(raw))
            found.append((MidiText(name, raw.tick, text, _KINDS[first]), [index]))
        elif status >> 4 in (0x8, 0x9):
            key = status & 0x0F, first
            if status >> 4 == 0x9 and raw.data[2]:
                playing[key].append(index)
            elif playing[key]:
                # The same pairing as in the reader.
                on = playing[key].pop()
                start = raws[on]
                length = raw.tick - start.tick
                note = MidiNote(name, start.tick, length, first, start.data[2], key[0])
                found.append((note, [on, index]))
    # Notes that start but never end. Games leave them out.
    for (channel, pitch), starts in playing.items():
        for on in starts:
            start = raws[on]
            found.append((MidiNote(name, start.tick, 0, pitch, start.data[2], channel), [on]))
    return sorted(found, key=lambda item: item[1][0])


# --- Writing


def _edit_track(
    name: str,
    raws: list[_Raw],
    change: Callable[[MidiEvent], MidiEvent | Iterable[MidiEvent] | None] | None,
    new: list[MidiEvent],
    notes: list[str],
) -> list[_Raw]:
    if change is None and not new:
        return raws
    kept: list[MidiEvent] = []
    removed: set[int] = set()
    added: list[_Raw] = []
    changed = len(notes)

    for event, places in _events(name, raws):
        result = event if change is None else change(event)
        if result == event:
            kept.append(event)
            continue
        if result is None:
            result = []
        items = [result] if isinstance(result, (MidiText, MidiNote)) else list(result)
        notes.append(f"[{name}] {event} -> {', '.join(map(str, items)) or 'removed'}")
        kept += items
        if event in items:
            items.remove(event)
        else:
            removed.update(places)
        for item in items:
            _check(item, name)
            # Anything still at the same tick keeps its place there.
            free = {raws[i].tick: raws[i].order for i in places if i in removed}
            added += _to_raw(item, free, _content(raws[places[0]]) if len(places) == 1 else b"")
    for event in new:
        notes.append(f"[{name}] added {event}")
        kept.append(event)
        added += _to_raw(event, {}, b"")
    if len(notes) == changed:
        return raws

    result_raws = [raw for index, raw in enumerate(raws) if index not in removed] + added
    result_raws.sort(key=lambda raw: (raw.tick, raw.order))
    end = next(raw for raw in result_raws if raw.order[0] == 3)
    result_raws.remove(end)
    end = _Raw(max([end.tick, *(raw.tick for raw in result_raws)]), end.order, end.data)
    result_raws.append(end)
    if Counter(event for event, _ in _events(name, result_raws)) != Counter(kept):
        raise ValueError(f"notes of the same pitch would overlap in {name!r}")
    return result_raws


def _check(event: MidiEvent, track: str) -> None:
    if event.track != track:
        raise ValueError(f"an event cannot move from {track!r} to {event.track!r}")
    if event.tick < 0:
        raise ValueError(f"tick must not be negative, got {event.tick}")
    if isinstance(event, MidiText):
        if event.kind not in _CODES:
            raise ValueError(f"not a kind of text: {event.kind!r}")
        check_single_line(event.text, "text")
        return
    if event.length < 1:
        raise ValueError(f"length must be at least 1, got {event.length}")
    if not (0 <= event.pitch < 128 and 1 <= event.velocity < 128 and 0 <= event.channel < 16):
        raise ValueError(f"pitch, velocity or channel is out of range: {event}")


def _to_raw(event: MidiEvent, places: dict[int, tuple[int, int]], old: bytes) -> list[_Raw]:
    """Encode an event. At one tick, notes end before anything else starts."""
    if isinstance(event, MidiText):
        try:
            old.decode()
            encoding = "utf-8"
        except UnicodeDecodeError:  # Stay with the older encoding.
            encoding = "cp1252"
        try:
            content = event.text.encode(encoding)
        except UnicodeEncodeError as error:
            raise ValueError(f"the text's encoding cannot store {event.text!r}") from error
        data = bytes([0xFF, _CODES[event.kind]]) + _number(len(content)) + content
        return [_Raw(event.tick, places.get(event.tick, (2, 0)), data)]
    end = event.tick + event.length
    on = struct.pack("3B", 0x90 | event.channel, event.pitch, event.velocity)
    off = struct.pack("3B", 0x80 | event.channel, event.pitch, 0)
    return [
        _Raw(event.tick, places.get(event.tick, (2, 0)), on),
        _Raw(end, places.get(end, (0, 0)), off),
    ]


def _encode(raws: list[_Raw]) -> bytes:
    parts = []
    tick = 0
    for raw in raws:
        parts += [_number(raw.tick - tick), raw.data]
        tick = raw.tick
    return b"".join(parts)


def _number(value: int) -> bytes:
    """Encode a variable-length number."""
    if value >= 1 << 28:
        raise ValueError(f"too large for a MIDI file: {value}")
    data = [value & 0x7F]
    while value := value >> 7:
        data.append(value & 0x7F | 0x80)
    return bytes(reversed(data))
