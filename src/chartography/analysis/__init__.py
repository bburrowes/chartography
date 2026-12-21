"""Computations on charts.

- ``hopo``: strum, HOPO and tap resolution.
- ``stats``: note counts and density.
- ``scoring``: base score and star cutoffs.
- ``starpower``: optimal paths and average multipliers.
- ``validation``: charting mistakes.
- ``files``: mistakes in files, images and ``song.ini``.
- ``rules``: scoring rules for each game.
"""

from chartography.analysis import files, hopo, rules, scoring, starpower, stats, validation

__all__ = ["files", "hopo", "rules", "scoring", "starpower", "stats", "validation"]
