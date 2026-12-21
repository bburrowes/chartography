"""Finding charting mistakes."""

from __future__ import annotations

from chartography.errors import Diagnostic
from chartography.model import Song


def validate(song: Song) -> list[Diagnostic]:
    """Check a song for charting mistakes.

    Looks for problems such as overlapping phrases, star power phrases without
    notes, unfinished solos and missing practice sections. The song is not
    changed.

    Args:
        song: Song to check.

    Returns:
        New problems in tick order, with those that have no position first.
        Problems found while loading are in ``song.diagnostics`` instead.

    Example:
        >>> for problem in validate(song):  # doctest: +SKIP
        ...     print(problem.tick, problem.message)
        15360 Star power phrase contains no notes
    """
    raise NotImplementedError
