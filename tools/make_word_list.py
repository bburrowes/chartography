"""Make the masked list of slurs that chartography includes: src/chartography/analysis/_words.bin.

Usage:
    uv run python tools/make_word_list.py               # downloads the pinned version
    uv run python tools/make_word_list.py --from FILE   # or uses a copy already saved

Either way, the list must be exactly the version pinned in
chartography.analysis.profanity (checked by its SHA-256), or nothing is written.
The list is only held in memory: only the masked file is written. To include a
newer version of the list, change _URL and _SHA256 there first.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path
from urllib.request import urlopen

from chartography.analysis import profanity

TARGET = Path(__file__).resolve().parent.parent / "src" / "chartography" / "analysis" / "_words.bin"


def main() -> int:
    """Check the list, mask it and write it. Gives 0 if it was written."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="source", type=Path, help="a saved copy of the list")
    options = parser.parse_args()
    if options.source is not None:
        data = options.source.read_bytes()
    else:
        with urlopen(profanity._URL, timeout=30) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != profanity._SHA256:
        print("That is not the pinned version of the list: nothing written.", file=sys.stderr)
        return 1
    masked = profanity.mask(data)
    if profanity.unmask(masked) != data:
        print("The masked list does not unmask to the same list: nothing written.", file=sys.stderr)
        return 1
    TARGET.write_bytes(masked)
    print(f"Wrote {TARGET} ({len(masked):,} bytes, from {len(data):,})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
