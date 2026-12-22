"""The list of slurs is replaced by made-up words, so that none are in this file."""

import json
import socket
from collections.abc import Iterator
from importlib.resources import files
from pathlib import Path

import pytest

from chartography import ChartError, Instrument, Song, TempoMap
from chartography.analysis import profanity
from chartography.analysis.lyrics import find_words, lines, words
from chartography.analysis.profanity import find_profanity
from chartography.edit import mark_explicit
from chartography.model import (
    Lyric,
    Metadata,
    Phrase,
    PhraseKind,
    TextEvent,
    VocalNote,
    VocalTrack,
)

LIST = [
    {"match": "blar*g|blar gy", "tags": ["racial"], "severity": 3},
    {"match": "mildish", "tags": ["racial"], "severity": 2},
    {"match": "zonk", "tags": ["general"], "severity": 4},
    {"match": "bedroomy", "tags": ["sexual"], "severity": 4},
    {"match": "sissy", "tags": ["lgbtq"], "severity": 3},
]


@pytest.fixture(autouse=True)
def made_up_list(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(profanity, "_word_list", lambda: LIST)
    profanity._strong_words.cache_clear()
    yield
    profanity._strong_words.cache_clear()


def sing(*syllables: str) -> Song:
    lyrics = [Lyric(tick, text) for tick, text in enumerate(syllables)]
    return Song(Metadata(), TempoMap(192), lyric_events=lyrics)


def test_syllables_are_joined() -> None:
    song = sing("<i>Hel-", "+", "lo</i>,", "kick=", "drum#", "one_two", "", "un-")
    assert [(word.tick, word.text) for word in words(song)] == [
        (0, "Hello,"),
        (3, "kick-drum"),
        (5, "one"),
        (5, "two"),
        (7, "un"),
    ]


def test_vocal_parts_are_included() -> None:
    song = sing("global")
    notes = [VocalNote(0, 10, 60, "sung#")]
    song.vocals[Instrument.HARMONY_1] = VocalTrack(Instrument.HARMONY_1, notes)
    assert [word.text for word in words(song)] == ["sung", "global"]


def test_lines_follow_the_chart_phrases() -> None:
    song = sing("<i>Hel-", "+", "lo</i>,", "kick=", "drum#", "one_two", "a\u00a7b", "-", "end")
    song.events = [
        TextEvent(1, "phrase_start"),  # "Hel-" comes before it, so is on its own line.
        TextEvent(4, "phrase_end"),
        TextEvent(5, "phrase_start"),
        TextEvent(7, "phrase_start"),  # A start also ends the phrase before.
    ]
    assert [(line.tick, line.text) for line in lines(song)] == [
        (0, "Hel"),
        (1, "lo, kick-"),  # The phrase starts with a slide.
        (4, "drum"),  # Between phrases.
        (5, "one two a\u203fb"),
        (7, "end"),
    ]


def test_lines_without_phrases_are_one_line() -> None:
    assert [line.text for line in lines(sing("Hel-", "lo", "world"))] == ["Hello world"]
    assert lines(sing()) == []


def test_lines_of_midi_vocals_use_their_phrases() -> None:
    song = sing("ignored")
    notes = [VocalNote(t, 10, 60, text) for t, text in enumerate(["Hel-", "lo", "there", "you"])]
    phrases = [
        Phrase(0, 2, PhraseKind.LYRICS),
        Phrase(0, 2, PhraseKind.LYRICS),  # Marked twice, as with both MIDI notes.
        Phrase(2, 2, PhraseKind.LYRICS),
        Phrase(0, 4, PhraseKind.STAR_POWER),
    ]
    song.vocals[Instrument.VOCALS] = VocalTrack(Instrument.VOCALS, notes, phrases=phrases)
    assert [line.text for line in lines(song)] == ["Hello", "there you"]


def test_finding_words() -> None:
    song = sing("Damn!", "damned", "d**n", "d***", "****", "condamn", "DAMN\u2019S")
    assert [w.text for w in find_words(song, ["damn"])] == ["Damn!", "d**n"]
    assert len(find_words(song, ["*damn*"])) == 5
    assert find_words(song, []) == []


@pytest.mark.parametrize(
    "text",
    ["Fuck!", "motherfuckin'", "un-fucking-real", "SHIT.", "bullshit", "shit's", "s**t", "f**king"]
    + ["blarg", "blargs", "zonk"],
)
def test_strong_words_count(text: str) -> None:
    assert find_profanity(sing(text))


@pytest.mark.parametrize(
    "text",
    ["damn", "hell", "ass", "bitch", "aishite", "doushite", "shitte", "shiitake", "f***"]
    + ["mildish", "bedroomy", "sissy", "blargen"],
)
def test_other_words_do_not(text: str) -> None:
    assert not find_profanity(sing(text))


def test_more_words_can_be_added() -> None:
    assert find_profanity(sing("bitches"), extra=["Bitch*"])


# --- The included list


def test_the_included_list_is_the_pinned_one_and_needs_no_internet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.undo()  # Use the real list. Nothing from it is shown here.

    def no_internet(*_: object, **__: object) -> None:
        raise AssertionError("the internet was used")

    monkeypatch.setattr(socket, "create_connection", no_internet)
    monkeypatch.setattr(socket.socket, "connect", no_internet)
    entries = profanity._word_list()
    assert len(entries) > 100 and {"match", "tags", "severity"} <= set(entries[0])
    # Its words are not readable in the file that holds them.
    masked = (files("chartography.analysis") / "_words.bin").read_bytes()
    words = {w for e in entries for w in e["match"].replace("*", "").split("|") if len(w) >= 4}
    assert not any(word.encode() in masked for word in words)


def test_masking_round_trips_and_damage_is_explained(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    data = json.dumps(LIST).encode()
    masked = profanity.mask(data)
    assert profanity.unmask(masked) == data and b"zonk" not in masked
    with pytest.raises(ValueError, match="not a masked"):
        profanity.unmask(data)
    # A changed list is caught by its checksum; a broken file is explained.
    monkeypatch.setattr(profanity, "unmask", lambda _: data)
    with pytest.raises(ChartError, match="not the expected one"):
        profanity._word_list()
    monkeypatch.undo()
    monkeypatch.setattr(profanity, "_FILE", "missing.bin")
    with pytest.raises(ChartError, match="cannot be read"):
        profanity._word_list()


# --- Marking songs


def make(folder: Path, lyric: str, ini: str = "[song]\nname = x\n") -> Path:
    event = f'  0 = E "lyric {lyric}"\n' if lyric else ""
    (folder / "notes.chart").write_text(
        f"[Song]\n{{\n  Resolution = 192\n}}\n[Events]\n{{\n{event}}}\n"
    )
    (folder / "song.ini").write_text(ini)
    return folder


def test_marking_songs(tmp_path: Path) -> None:
    edit = mark_explicit(make(tmp_path, "Fuck!"))
    assert edit is not None
    assert edit.changes == ("explicit_lyrics: added as 'True'", "found: fuck!")
    assert mark_explicit(make(tmp_path, "hello")) is None
    clean = mark_explicit(tmp_path, mark_clean=True)
    assert clean is not None and b"explicit_lyrics = False" in clean.after
    assert mark_explicit(make(tmp_path, ""), mark_clean=True) is None  # No lyrics to go by.


def test_a_charters_choice_is_kept_unless_asked(tmp_path: Path) -> None:
    make(tmp_path, "shit", "[song]\nexplicit_lyrics = False\n")
    assert mark_explicit(tmp_path) is None
    edit = mark_explicit(tmp_path, overwrite=True)
    assert edit is not None and b"explicit_lyrics = True" in edit.after
