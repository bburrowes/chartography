"""A small, tolerant parser for Standard MIDI Files.

General MIDI libraries reject files that games accept. Charts often have
``0xFF`` bytes inside SysEx events, carry running status across meta events, or
store the wrong length for a track.
"""

from __future__ import annotations

import struct
from collections import defaultdict
from dataclasses import dataclass, field

from chartography.errors import ChartParseError, Severity
from chartography.io._common import Problems
from chartography.io.text import decode_text


@dataclass(frozen=True, slots=True)
class MidiNote:
    """A note with its length worked out."""

    tick: int
    length: int
    pitch: int
    velocity: int
    channel: int


@dataclass(slots=True)
class MidiTrack:
    """Events of one track, grouped by kind. Times are absolute ticks."""

    names: list[tuple[int, str]] = field(default_factory=list)
    notes: list[MidiNote] = field(default_factory=list)
    texts: list[tuple[int, str]] = field(default_factory=list)
    sysex: list[tuple[int, bytes]] = field(default_factory=list)
    tempos: list[tuple[int, int]] = field(default_factory=list)  # Microseconds per beat.
    signatures: list[tuple[int, int, int]] = field(default_factory=list)


@dataclass(slots=True)
class MidiFile:
    """A whole file."""

    resolution: int
    tracks: list[MidiTrack]


def parse_midi(data: bytes, problems: Problems) -> MidiFile:
    """Parse a MIDI file, keeping whatever can be read from damaged tracks."""
    if data[:4] != b"MThd" or len(data) < 14:
        raise ChartParseError("not a MIDI file")
    header_length, midi_format, _, division = struct.unpack(">IHHH", data[4:14])
    if midi_format == 2:
        raise ChartParseError("MIDI format 2 is not supported")
    if division == 0 or division & 0x8000:
        raise ChartParseError("the MIDI file does not use ticks per quarter note")

    tracks: list[MidiTrack] = []
    position = 8 + header_length
    while position + 8 <= len(data):
        kind = data[position : position + 4]
        start = position + 8
        end = start + int.from_bytes(data[position + 4 : start])
        source = f"MIDI track {len(tracks)}"
        if kind != b"MTrk":
            problems.add(
                "damaged-midi", "Data between tracks", source=source, severity=Severity.ERROR
            )
            position = data.find(b"MTrk", position)
            if position < 0:
                break
            continue
        if end != len(data) and data[end : end + 4] != b"MTrk":
            # The length is wrong, so rely on the end-of-track event instead.
            problems.add(
                "damaged-midi", "Track length is wrong", source=source, severity=Severity.ERROR
            )
            end = len(data)
        track, position = _parse_track(data, start, end, source, problems)
        tracks.append(track)
        if data[end : end + 4] == b"MTrk":
            position = end
    if not tracks:
        raise ChartParseError("the MIDI file has no tracks")
    return MidiFile(division, tracks)


def _parse_track(
    data: bytes, position: int, end: int, source: str, problems: Problems
) -> tuple[MidiTrack, int]:
    """Parse events until the end of the track, and return where that was."""
    track = MidiTrack()
    # Tick and velocity of notes that have started, by channel and pitch.
    open_notes: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    tick = status = 0

    def close(channel: int, pitch: int) -> None:
        # Clone Hero ends the most recent note first. Where a note starts just
        # before the last one ends, the readers sort out the overlap.
        start, velocity = open_notes[channel, pitch].pop()
        track.notes.append(MidiNote(start, tick - start, pitch, velocity, channel))

    try:
        while position < end:
            delta, position = _variable_length(data, position)
            tick += delta
            if data[position] >= 0x80:
                event = data[position]
                position += 1
            elif status:
                event = status
            else:
                raise ValueError("data without a status")

            if event == 0xFF:
                kind = data[position]
                length, position = _variable_length(data, position + 1)
                content = data[position : position + length]
                position += length
                if kind == 0x2F:
                    break
                _add_meta(track, tick, kind, content)
            elif event in (0xF0, 0xF7):
                length, position = _variable_length(data, position)
                track.sysex.append((tick, data[position : position + length]))
                position += length
            elif event > 0xF0:
                raise ValueError(f"unexpected event {event:#x}")
            else:
                status = event
                kind, channel = event >> 4, event & 0x0F
                pitch, velocity = data[position], 0
                position += 1
                if kind not in (0xC, 0xD):
                    velocity = data[position]
                    position += 1
                if kind == 0x9 and velocity:
                    open_notes[channel, pitch].append((tick, velocity))
                elif kind in (0x8, 0x9) and open_notes[channel, pitch]:
                    close(channel, pitch)
    except (IndexError, ValueError):
        problems.add(
            "damaged-midi",
            "Track could only be read in part",
            source=source,
            tick=tick,
            severity=Severity.ERROR,
        )
        position = end

    for waiting in open_notes.values():
        for start, _ in waiting:
            problems.add(
                "unfinished-note", "Note never ends, so it is left out", source=source, tick=start
            )
    track.notes.sort(key=lambda note: (note.tick, note.pitch))
    return track, position


def _variable_length(data: bytes, position: int) -> tuple[int, int]:
    """Read a variable-length number, and return where it ended."""
    value = 0
    for _ in range(4):
        byte = data[position]
        position += 1
        value = value << 7 | byte & 0x7F
        if byte < 0x80:
            return value, position
    raise ValueError("number is too long")


def _add_meta(track: MidiTrack, tick: int, kind: int, content: bytes) -> None:
    if kind == 0x03:
        track.names.append((tick, decode_text(content).strip()))
    elif 0x01 <= kind <= 0x0F:
        track.texts.append((tick, decode_text(content).strip()))
    elif kind == 0x51 and len(content) == 3:
        track.tempos.append((tick, int.from_bytes(content)))
    elif kind == 0x58 and len(content) >= 2:
        track.signatures.append((tick, content[0], content[1]))
