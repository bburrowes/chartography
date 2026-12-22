"""Finding strong profanity and slurs in lyrics.

Slurs come from a list by David Sojevic
(https://github.com/dsojevic/profanity-list, MIT licence; see
THIRD_PARTY_NOTICES.md). The list is part of this package, so nothing is ever
downloaded or saved. It is kept masked in ``_words.bin``, so that its words are
not readable in the package's files, and is unmasked in memory when it is first
needed. Masking only hides the words from view: anyone can unmask them, as this
module does. ``tools/make_word_list.py`` makes the file.
"""

from __future__ import annotations

import hashlib
import json
import re
import zlib
from collections.abc import Iterable
from functools import lru_cache
from importlib.resources import files
from typing import Any, Final

from chartography.analysis.lyrics import _search
from chartography.errors import ChartError
from chartography.model import Lyric, Song

# The exact version included, so that results never change by themselves. Where it
# came from, and its checksum, which is checked each time it is unmasked.
_URL: Final = (
    "https://raw.githubusercontent.com/dsojevic/profanity-list/"
    "c27924319aa9bd6f917e3782b4f4b6604a50b652/en.json"
)
_SHA256: Final = "bcf8bfc09dd3f7480972cb041a4cba291a6ff16a6fbf29022d5d679e3c39502c"
_FILE: Final = "_words.bin"
_MAGIC: Final = b"CGWL1"  # chartography word list, version 1 of the masking.
_KEY: Final = hashlib.sha256(b"chartography: a masked word list, not a secret").digest()

# The list only has some forms of these. Anything looser would match Japanese
# verbs such as "aishite", which are common in lyrics.
_STRONG: Final = (
    r"\w*fuck\w*",
    r"(?:ape|bat|bull|chicken|dip|dog|horse)?shit(?:s|ty|tier|tiest|ting|ted|ter|ters)?",
    r"shit(?:bag|face|head|hole|load|show|stain|storm)\w*",
)
_SWEARS: Final = ("fuck", "fucks", "fucked", "fucker", "fucking", "shit", "shits", "shitty")
_SLUR_TAGS: Final = frozenset({"racial", "religious", "lgbtq"})
# Words with those tags that are not slurs, or are too mild.
_ALLOWED: Final = frozenset({"bicon", "cishet", "enby", "pansy", "sissy"})


def find_profanity(song: Song, *, extra: Iterable[str] = ()) -> list[Lyric]:
    """Find strong profanity and slurs in a song's lyrics.

    Only the strongest swear words count. Milder ones do not, but can be added
    with ``extra``. Words that are partly censored, such as ``s**t``, count too.
    Only English is covered.

    The list of slurs is part of this package, so no internet connection is needed.

    Args:
        song: Song to search.
        extra: More words to look for, where ``*`` stands for any letters.

    Returns:
        Each match with the tick where it starts.

    Raises:
        ChartError: If the included list is damaged.

    Example:
        >>> from chartography import load
        >>> song = load("My pack/Example")  # doctest: +SKIP
        >>> [word.tick for word in find_profanity(song, extra=["damn*"])]  # doctest: +SKIP
        [15360, 23040]
    """
    patterns, plain = _strong_words()
    extra = [word.lower() for word in extra]
    more = [re.escape(word).replace(r"\*", r"\w*") for word in extra]
    pattern = re.compile("|".join([*patterns, *more]))
    return _search(song, pattern, [*plain, *(word.replace("*", "") for word in extra)])


@lru_cache(maxsize=1)
def _strong_words() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Make patterns for the words that count, and list their plain spellings."""
    patterns, plain = list(_STRONG), list(_SWEARS)
    for entry in _word_list():
        tags, severity = set(entry["tags"]), entry["severity"]
        if not (severity >= 4 and "general" in tags or severity >= 3 and tags & _SLUR_TAGS):
            continue
        for word in entry["match"].replace("*", "").split("|"):
            # Phrases are too easy to mistake.
            if re.fullmatch(r"[a-z]+", word) and word not in _ALLOWED:
                patterns.append(word + "[sz]?")
                plain.append(word)
    return tuple(patterns), tuple(plain)


def _word_list() -> list[dict[str, Any]]:
    """Unmask the included list, in memory, and check that it is the expected one."""
    try:
        data = unmask((files(__package__) / _FILE).read_bytes())
    except (OSError, ValueError, zlib.error) as error:
        raise ChartError(f"the included list of slurs cannot be read: {error}") from error
    if hashlib.sha256(data).hexdigest() != _SHA256:
        raise ChartError("the included list of slurs is not the expected one")
    entries: list[dict[str, Any]] = json.loads(data)
    return entries


def mask(data: bytes) -> bytes:
    """Hide data from view: compress it, then mix it with a fixed key.

    This is not encryption: ``unmask`` undoes it, with no secret needed.

    Args:
        data: What to hide.

    Returns:
        The masked data.

    Example:
        >>> masked = mask(b"some words")
        >>> b"words" in masked, unmask(masked)
        (False, b'some words')
    """
    return _MAGIC + _mix(zlib.compress(data, 9))


def unmask(masked: bytes) -> bytes:
    """Undo ``mask``.

    Args:
        masked: Data made by ``mask``.

    Returns:
        The data as it was.

    Raises:
        ValueError: If the data was not made by ``mask``.

    Example:
        >>> unmask(mask(b"hello"))
        b'hello'
    """
    if not masked.startswith(_MAGIC):
        raise ValueError("not a masked word list")
    return zlib.decompress(_mix(masked[len(_MAGIC) :]))


def _mix(data: bytes) -> bytes:
    """XOR with the key, repeated. Doing it twice gives the data back."""
    key = (_KEY * (len(data) // len(_KEY) + 1))[: len(data)]
    return bytes(a ^ b for a, b in zip(data, key, strict=True))
