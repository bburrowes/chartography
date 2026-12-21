from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from chartography import ChartError, load
from chartography.edit import MidiNote, MidiText, edit_chart, edit_midi
from chartography.model.events import Section

END = b"\xff\x2f\x00"
TEMPO = b"\x00\xff\x51\x03\x07\xa1\x20\x00" + END
SYSEX = b"\xf0\x08PS\x00\x00\x03\x04\x01\xf7"


def track(name: str, events: bytes) -> bytes:
    """Build a track. Events come with their own (one byte) delta times."""
    data = b"\x00\xff\x03" + bytes([len(name)]) + name.encode() + events
    return data if data.endswith(END) else data + b"\x00" + END


def text(content: bytes, kind: int = 1) -> bytes:
    return bytes([0xFF, kind, len(content)]) + content


def midi(*tracks: bytes) -> bytes:
    head = b"MThd" + (6).to_bytes(4) + b"\x00\x01\x00\x02\x01\xe0"
    return head + b"".join(b"MTrk" + len(t).to_bytes(4) + t for t in tracks)


EVENTS = track("EVENTS", b"\x00" + text(b"[section Solo_1]"))
# Two notes with the status left out of all but the first event, then SysEx and a third note.
GUITAR = track(
    "PART GUITAR",
    b"\x00\x90\x60\x64" + b"\x0a\x60\x00" + b"\x0a\x61\x64" + b"\x0a\x61\x00"
    b"\x00" + SYSEX + b"\x0a\x92\x62\x50" + b"\x0a\x82\x62\x40",
)


@pytest.fixture
def chart(tmp_path: Path) -> Path:
    path = tmp_path / "notes.mid"
    path.write_bytes(midi(TEMPO, EVENTS, GUITAR))
    return path


def guitar(path: Path) -> list[Any]:
    """List the guitar events in a file."""
    found = []

    def look(event: Any) -> Any:
        if event.track == "PART GUITAR":
            found.append(event)
        return event

    assert not edit_midi(path, look).changed
    return found


def on(pitch: int, change: Callable[[MidiNote], Any]) -> Callable[[Any], Any]:
    """Change only the notes of one pitch."""
    return lambda e: change(e) if isinstance(e, MidiNote) and e.pitch == pitch else e


def test_nothing_to_change(chart: Path) -> None:
    before = chart.read_bytes()
    for edit in (edit_midi(chart), edit_midi(chart, lambda event: event)):
        assert not edit.changed
        assert edit.after == before
    assert guitar(chart) == [
        MidiNote("PART GUITAR", 0, 10, 96),
        MidiNote("PART GUITAR", 20, 10, 97),
        MidiNote("PART GUITAR", 40, 10, 98, 80, 2),
    ]


def test_rename_section(chart: Path) -> None:
    edit = edit_midi(
        chart.parent,
        lambda e: replace(e, text="[section Solo 1]") if isinstance(e, MidiText) else e,
    )
    assert edit.changes == ("[EVENTS] 0 text '[section Solo_1]' -> 0 text '[section Solo 1]'",)
    # Only that text differs, and the other tracks are the same down to the byte.
    renamed = track("EVENTS", b"\x00" + text(b"[section Solo 1]"))
    assert edit.after == midi(TEMPO, renamed, GUITAR)
    assert edit_midi(chart).before == edit.before  # Not saved yet.
    edit.save()
    assert load(chart).sections == [Section(0, "Solo 1")]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (lambda n: None, []),
        (lambda n: replace(n, tick=60), [(60, 10, 97)]),
        (lambda n: replace(n, tick=5), [(5, 10, 97)]),
        (lambda n: replace(n, length=90), [(20, 90, 97)]),
        (lambda n: replace(n, pitch=99), [(20, 10, 99)]),
        (lambda n: [n, replace(n, pitch=100)], [(20, 10, 97), (20, 10, 100)]),
        (lambda n: [n, replace(n, tick=30)], [(20, 10, 97), (30, 10, 97)]),
    ],
)
def test_change_note(chart: Path, change: Any, expected: list[tuple[int, int, int]]) -> None:
    others = [e for e in guitar(chart) if e.pitch != 97]
    edit = edit_midi(chart, on(97, change))
    assert len(edit.changes) == 1
    assert SYSEX in edit.after
    assert edit.after.startswith(midi(TEMPO, EVENTS))
    edit.save()
    found = guitar(chart)
    assert [e for e in found if e in others] == others
    assert sorted((e.tick, e.length, e.pitch) for e in found if e not in others) == expected


def test_add(chart: Path) -> None:
    new = [MidiNote("PART GUITAR", 1000, 480, 116), MidiText("EVENTS", 960, "[end]")]
    edit = edit_midi(chart, add=new)
    assert edit.changes == (
        "[EVENTS] added 960 text '[end]'",
        "[PART GUITAR] added 1000 note 116, length 480, velocity 100",
    )
    edit.save()
    assert new[0] in guitar(chart)  # Beyond the old end of the track.
    assert [e.text for e in load(chart).events] == ["end"]
    with pytest.raises(ValueError, match="no track called 'PART BASS'"):
        edit_midi(chart, add=[MidiNote("PART BASS", 0, 10, 96)])


def test_overlap_is_refused(chart: Path) -> None:
    with pytest.raises(ValueError, match="same pitch would overlap in 'PART GUITAR'"):
        edit_midi(chart, add=[MidiNote("PART GUITAR", 5, 10, 96)])


def test_older_text_encoding(tmp_path: Path) -> None:
    path = tmp_path / "notes.mid"
    path.write_bytes(midi(TEMPO, track("EVENTS", b"\x00" + text(b"caf\xe9", 5))))

    def shout(event: Any) -> Any:
        return replace(event, text=event.text + "é!")

    assert text(b"caf\xe9\xe9!", 5) in edit_midi(path, shout).after
    with pytest.raises(ValueError, match="encoding cannot store"):
        edit_midi(path, lambda e: replace(e, text="歌"))


@pytest.mark.parametrize(
    ("event", "message"),
    [
        (MidiNote("PART GUITAR", -1, 10, 96), "tick"),
        (MidiNote("PART GUITAR", 0, 0, 96), "length"),
        (MidiNote("PART GUITAR", 0, 10, 128), "out of range"),
        (MidiNote("PART GUITAR", 0, 10, 96, velocity=0), "out of range"),
        (MidiNote("PART GUITAR", 0, 10, 96, channel=16), "out of range"),
        (MidiNote("PART GUITAR", 1 << 29, 10, 96), "too large"),
        (MidiText("EVENTS", 0, "a\nb"), "text"),
        (MidiText("EVENTS", 0, "a", "tempo"), "not a kind of text"),
    ],
)
def test_impossible_events(chart: Path, event: Any, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        edit_midi(chart, add=[event])


def test_cannot_move_track(chart: Path) -> None:
    with pytest.raises(ValueError, match="cannot move from 'PART GUITAR' to 'PART BASS'"):
        edit_midi(chart, on(96, lambda n: replace(n, track="PART BASS")))


def test_wrong_files(chart: Path, tmp_path: Path) -> None:
    whole = chart.read_bytes()
    for damaged in (b"text", whole[:-5], whole + b"junk", midi(b"\x00\x40\x40\x00" + END)):
        chart.write_bytes(damaged)
        with pytest.raises(ChartError):
            edit_midi(chart)
    with pytest.raises(ValueError, match="use edit_midi"):
        edit_chart(chart)
    other = tmp_path / "other.chart"
    other.write_text("[Song]\n{\n}\n")
    with pytest.raises(ValueError, match="use edit_chart"):
        edit_midi(other)
