"""The list of slurs is replaced by made-up words, so that none are in this file."""

import hashlib
import json
from collections.abc import Iterator
from io import BytesIO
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


# --- Downloading the list


def test_the_list_is_downloaded_once_and_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()  # Use the real function.
    data = json.dumps(LIST).encode()
    asked = []

    def download(url: str, timeout: float) -> BytesIO:
        asked.append(url)
        return BytesIO(data)

    monkeypatch.setattr(profanity, "_cache_folder", lambda: tmp_path / "cache")
    monkeypatch.setattr(profanity, "urlopen", download)
    with pytest.raises(ChartError, match="not the expected one"):
        profanity._word_list()
    monkeypatch.setattr(profanity, "_SHA256", hashlib.sha256(data).hexdigest())
    assert profanity._word_list() == profanity._word_list() == LIST
    assert len(asked) == 2  # Once for the wrong list, and once for the right one.


def test_being_offline_is_explained(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()

    def fail(url: str, timeout: float) -> BytesIO:
        raise OSError("no connection")

    monkeypatch.setattr(profanity, "_cache_folder", lambda: tmp_path)
    monkeypatch.setattr(profanity, "urlopen", fail)
    with pytest.raises(ChartError, match="no connection"):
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
