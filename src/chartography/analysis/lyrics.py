"""Putting lyrics together from syllables, and searching them."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Final

from chartography.model import Lyric, Song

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
