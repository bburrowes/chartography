"""Record which charts are official, by the MD5 of the chart file.

Official charts never change, so the tests that load real songs only use these,
wherever they are kept. Clone Hero's leaderboards identify songs the same way.

Usage:
    uv run python tools/official_charts.py "D:/Games/Clone Hero/Base Games"

The folder holds one folder per game, such as "Guitar Hero III", with the songs
inside. Charts are only read. The result is written to
tests/data/official_charts.json.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

from chartography.io import choose_chart

OUTPUT = Path(__file__).parents[1] / "tests" / "data" / "official_charts.json"


def chart_hashes(game: Path) -> list[str]:
    """MD5 of the chart that would be loaded from each song folder of a game."""
    found = set()
    for folder, _, names in os.walk(game):
        chosen = choose_chart(names)
        if chosen is not None:
            found.add(hashlib.md5(Path(folder, chosen).read_bytes()).hexdigest())
    return sorted(found)


def main(root: Path) -> None:
    """Write the hashes of every game below ``root``."""
    games = {game.name: chart_hashes(game) for game in sorted(root.iterdir()) if game.is_dir()}
    games = {name: hashes for name, hashes in games.items() if hashes}
    OUTPUT.write_text(json.dumps(games, indent=1) + "\n", "utf-8")
    total = sum(len(hashes) for hashes in games.values())
    print(f"{total} charts from {len(games)} games written to {OUTPUT}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
