"""Finding strong profanity and slurs in lyrics.

Slurs come from a list by David Sojevic
(https://github.com/dsojevic/profanity-list, MIT licence). It is downloaded the
first time it is needed and then kept, so that none of them are in this package.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any, Final
from urllib.request import urlopen

from chartography.analysis.lyrics import _search
from chartography.errors import ChartError
from chartography.model import Lyric, Song

# One exact version, so that results never change by themselves.
_URL: Final = (
    "https://raw.githubusercontent.com/dsojevic/profanity-list/"
    "c27924319aa9bd6f917e3782b4f4b6604a50b652/en.json"
)
_SHA256: Final = "bcf8bfc09dd3f7480972cb041a4cba291a6ff16a6fbf29022d5d679e3c39502c"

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

    The first call downloads a list of slurs, which needs an internet connection.

    Args:
        song: Song to search.
        extra: More words to look for, where ``*`` stands for any letters.

    Returns:
        Each match with the tick where it starts.

    Raises:
        ChartError: If the list could not be downloaded.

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
    """Read the list, downloading it if there is no intact copy."""
    path = _cache_folder() / "profanity-list-1.0.0.json"
    data = path.read_bytes() if path.is_file() else b""
    if hashlib.sha256(data).hexdigest() != _SHA256:
        try:
            with urlopen(_URL, timeout=30) as response:
                data = response.read()
        except OSError as error:
            raise ChartError(f"the list of slurs could not be downloaded: {error}") from error
        if hashlib.sha256(data).hexdigest() != _SHA256:
            raise ChartError("the downloaded list of slurs is not the expected one")
        path.parent.mkdir(parents=True, exist_ok=True)
        # Several processes may do this at once, so move a finished file into place.
        handle, name = tempfile.mkstemp(dir=path.parent)
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        try:
            os.replace(name, path)
        except PermissionError:  # Windows, while another process reads its own copy.
            os.unlink(name)
    entries: list[dict[str, Any]] = json.loads(data)
    return entries


def _cache_folder() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    else:
        base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base, "chartography")
