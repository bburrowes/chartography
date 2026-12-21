"""Putting lyrics together from syllables, and searching them."""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Iterator
from typing import Final

from chartography.model import Instrument, Lyric, PhraseKind, Song, TextEvent

_TAG: Final = re.compile(r"</?[a-zA-Z][^<>]*>")
_MARKUP: Final = "#^*%/$+"  # Says how a syllable is sung. Only used at its end.
_JOINT: Final = "\u00a7"  # Two syllables sung as one, shown with a space.
_HIDDEN: Final = "*#@$!"  # Stand in for letters in censored words.


def words(song: Song) -> list[Lyric]:
    """Join the syllables of a song's lyrics into words.

    Args:
        song: Song to read. Covers lead vocals, harmonies and lyrics without
            vocal notes.

    Returns:
        Words with the tick where each starts, one vocal part after another.
        Punctuation is kept, and markup is removed.

    Example:
        >>> from chartography.model import Metadata, TempoMap
        >>> lyrics = [Lyric(0, "Hel-"), Lyric(96, "lo,"), Lyric(192, "world#")]
        >>> song = Song(Metadata(), TempoMap(192), lyric_events=lyrics)
        >>> [word.text for word in words(song)]
        ['Hello,', 'world']
    """
    parts = [[Lyric(n.tick, n.lyric) for n in part.notes] for part in song.vocals.values()]
    return [word for part in [*parts, song.lyric_events] for word in _join(part)]


def _join(syllables: Iterable[Lyric]) -> Iterator[Lyric]:
    start, word = 0, ""
    for syllable in syllables:
        text = _TAG.sub("", syllable.text).strip().rstrip(_MARKUP)
        if not text:  # A slide to another pitch, not a new syllable.
            continue
        if not word:
            start = syllable.tick
        if text[-1] == "-":
            word += text[:-1]
            continue
        if text[-1] == "=":  # A hyphen that is shown.
            word += text[:-1] + "-"
            continue
        yield from _split(start, word + text)
        word = ""
    yield from _split(start, word)


def _split(tick: int, text: str) -> Iterator[Lyric]:
    """Separate words that share a syllable."""
    return (Lyric(tick, word) for word in re.split(rf"[\s_{_JOINT}]+", text) if word)


def lines(song: Song) -> list[Lyric]:
    """Put the lead vocal lyrics together into lines, as Clone Hero shows them.

    Each phrase is one line. Syllables that end in ``-`` join the next one
    without it, and ones that end in ``=`` join it with a hyphen. ``_`` is
    shown as a space and ``§`` as ``‿``. Markup is removed, and so are ``+``
    syllables, which only slide to another pitch. Syllables outside every
    phrase are kept, on lines of their own.

    Args:
        song: Song to read. Uses the lead vocal track if it has lyrics, and
            otherwise the lyrics in the events, with ``phrase_start`` and
            ``phrase_end`` events marking the phrases.

    Returns:
        One entry for each line, with the tick of its first syllable. Empty if
        the song has no lyrics.

    Example:
        >>> from chartography.model import Metadata, TempoMap, TextEvent
        >>> syllables = ["I", "can't", "be-", "lieve", "it's", "real=", "ly", "true#"]
        >>> lyrics = [Lyric(tick * 96, text) for tick, text in enumerate(syllables)]
        >>> events = [TextEvent(0, "phrase_start"), TextEvent(384, "phrase_start")]
        >>> song = Song(Metadata(), TempoMap(192), lyric_events=lyrics, events=events)
        >>> [line.text for line in lines(song)]
        ["I can't believe", "it's real-ly true"]
    """
    lead = song.vocals.get(Instrument.VOCALS)
    spans: list[tuple[int, float]]
    if lead is not None and any(note.lyric for note in lead.notes):
        syllables = [Lyric(note.tick, note.lyric) for note in lead.notes if note.lyric]
        spans = [(p.tick, p.end) for p in lead.phrases if p.kind is PhraseKind.LYRICS]
    else:
        syllables = sorted(song.lyric_events, key=lambda syllable: syllable.tick)
        spans = _chart_phrases(song.events)
    spans = _merged(spans)

    groups: list[tuple[int | None, list[Lyric]]] = []
    for syllable in syllables:
        phrase = next(
            (n for n, (start, end) in enumerate(spans) if start <= syllable.tick < end), None
        )
        if groups and groups[-1][0] == phrase:
            groups[-1][1].append(syllable)
        else:
            groups.append((phrase, [syllable]))
    found = []
    for _, group in groups:
        text = _line(group)
        if text:
            found.append(Lyric(group[0].tick, text))
    return found


def _chart_phrases(events: Iterable[TextEvent]) -> list[tuple[int, float]]:
    """Phrases from ``phrase_start`` and ``phrase_end`` events. A start also ends a phrase."""
    spans: list[tuple[int, float]] = []
    start = None
    for event in sorted(events, key=lambda item: item.tick):
        text = event.text.strip()
        if text not in ("phrase_start", "phrase_end"):
            continue
        if start is not None:
            spans.append((start, event.tick))
        start = event.tick if text == "phrase_start" else None
    if start is not None:
        spans.append((start, math.inf))
    return spans


def _merged(spans: Iterable[tuple[int, float]]) -> list[tuple[int, float]]:
    """Join phrases that overlap, as when a MIDI file marks one with both notes."""
    merged: list[tuple[int, float]] = []
    for start, end in sorted(spans):
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _line(syllables: Iterable[Lyric]) -> str:
    """Join one phrase's syllables as Clone Hero shows them."""
    text, joined = "", True
    for syllable in syllables:
        part = _TAG.sub("", syllable.text).strip().rstrip(_MARKUP)
        if not part:  # A slide to another pitch, not a new syllable.
            continue
        joins = part[-1] in "-="
        if part[-1] == "-":
            part = part[:-1]
        elif part[-1] == "=":
            part = part[:-1] + "-"
        part = part.replace("_", " ").replace(_JOINT, "\u203f")
        text += ("" if joined or not text else " ") + part
        joined = joins
    return " ".join(text.split())


def find_words(song: Song, wanted: Iterable[str]) -> list[Lyric]:
    """Find particular words in a song's lyrics.

    Upper and lower case are the same. Words that are partly censored, such as
    ``s**t``, are found too.

    Args:
        song: Song to search.
        wanted: Words to look for, where ``*`` stands for any letters.

    Returns:
        Each match with the tick where it starts.

    Example:
        >>> from chartography.model import Metadata, TempoMap
        >>> lyrics = [Lyric(0, "Dan-"), Lyric(96, "cing"), Lyric(192, "dance!")]
        >>> song = Song(Metadata(), TempoMap(192), lyric_events=lyrics)
        >>> [word.text for word in find_words(song, ["danc*"])]
        ['Dancing', 'dance!']
    """
    wanted = [word.lower() for word in wanted]
    patterns = [re.escape(word).replace(r"\*", r"\w*") for word in wanted]
    pattern = re.compile("|".join(patterns) or r"(?!)")
    return _search(song, pattern, [word.replace("*", "") for word in wanted])


def _search(song: Song, pattern: re.Pattern[str], plain: list[str]) -> list[Lyric]:
    """Find words that match a pattern, or that could be ``plain`` ones once censored."""
    found = []
    for word in words(song):
        pieces = re.split(rf"[^\w{_HIDDEN}]+", re.sub("['\u2019]", "", word.text.lower()))
        if any(pattern.fullmatch(p.strip("!")) or _censored(p, plain) for p in pieces):
            found.append(word)
    return found


def _censored(piece: str, wanted: list[str]) -> bool:
    """Whether a word with some letters hidden could be one of those wanted."""
    piece = piece.rstrip("!")
    hidden = sum(letter in _HIDDEN for letter in piece)
    # Needs the first letter and one more to go by.
    if not hidden or len(piece) - hidden < 2 or not piece[0].isalpha():
        return False
    pattern = "".join(r"\w" if letter in _HIDDEN else re.escape(letter) for letter in piece)
    return any(re.fullmatch(pattern, word) for word in wanted)
