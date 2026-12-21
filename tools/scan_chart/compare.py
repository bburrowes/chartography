"""Compare chartography with scan-chart, the library behind Bridge's chart checker.

This is only for development. It needs Node.js, and this once in this folder:

    npm install --ignore-scripts

Then, from the project folder:

    uv run python tools/scan_chart/compare.py "D:/Songs" --songs 300

Songs are only read. The same ones are picked each time unless --seed changes.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
from typing import Any

import chartography as cg
from chartography.analysis.files import _SEVERITIES, validate_folder
from chartography.analysis.hopo import resolve
from chartography.analysis.validation import _EXTRA_CODES, validate
from chartography.model import (
    DrumFlag,
    DrumKit,
    DrumNote,
    DrumPad,
    Fret,
    GHLFret,
    NoteKind,
    PhraseKind,
)

HERE = Path(__file__).parent
INSTRUMENTS = {
    "guitar": "GUITAR",
    "guitarcoop": "COOP_GUITAR",
    "rhythm": "RHYTHM",
    "bass": "BASS",
    "keys": "KEYS",
    "drums": "DRUMS",
    "guitarghl": "GHL_GUITAR",
    "guitarcoopghl": "GHL_COOP_GUITAR",
    "rhythmghl": "GHL_RHYTHM",
    "bassghl": "GHL_BASS",
}
LANES: dict[Any, int] = {lane: number for number, lane in enumerate(Fret, start=1)}
LANES |= {GHLFret.OPEN: 1, **{lane: n for n, lane in enumerate(list(GHLFret)[1:], start=7)}}
PADS = {DrumPad.KICK: 13, DrumPad.RED: 14, DrumPad.YELLOW: 15, DrumPad.BLUE: 16}
KINDS = {NoteKind.STRUM: 1, NoteKind.HOPO: 2, NoteKind.TAP: 4}
DRUM_FLAGS = {
    DrumFlag.DOUBLE_KICK: 8,
    DrumFlag.FLAM: 256,
    DrumFlag.GHOST: 512,
    DrumFlag.ACCENT: 1024,
    DrumFlag.DISCO_FLIP: 128,
}
DISCO = 128
DISCO_NO_FLIP = 64  # Only changes which audio is muted.


def modifiers(metadata: cg.model.Metadata) -> dict[str, Any]:
    """Settings in the form scan-chart takes them."""
    return {
        "hopo_frequency": metadata.hopo_frequency or 0,
        "eighthnote_hopo": bool(metadata.eighth_note_hopo),
        "multiplier_note": metadata.multiplier_note or 0,
        "sustain_cutoff_threshold": -1
        if metadata.sustain_cutoff is None
        else metadata.sustain_cutoff,
        "chord_snap_threshold": 0,  # Not supported here, and very rare.
        "five_lane_drums": bool(metadata.five_lane_drums),
        "pro_drums": bool(metadata.pro_drums),
    }


def drum_notes(track: Any) -> list[Any]:
    """Notes of a drum track in scan-chart's form."""
    result = []
    for note in track.notes:
        assert isinstance(note, DrumNote)
        both = {DrumPad.ORANGE, DrumPad.GREEN} <= {pad for pad, _, _ in note.pads}
        group: dict[int, list[int]] = {}
        for pad, length, flags in note.pads:
            kind = PADS.get(pad, 17)
            if pad is DrumPad.GREEN and both:
                kind = 16
            value = sum(number for flag, number in DRUM_FLAGS.items() if flag in flags)
            if pad is not DrumPad.KICK:
                value |= 32 if DrumFlag.CYMBAL in flags else 16
            # The longest of two notes in one lane is kept, then the highest flags.
            group[kind] = max(group.get(kind, [kind, -1, 0]), [kind, length, value])
        result.append([note.tick, sorted(group.values())])
    return result


def fret_notes(track: Any, tempo_map: cg.TempoMap) -> list[Any]:
    """Notes of a fretted track in scan-chart's form."""
    result = []
    for note, kind in zip(track.notes, resolve(track, tempo_map), strict=True):
        result.append(
            [note.tick, sorted([LANES[lane], length, KINDS[kind]] for lane, length in note.lanes)]
        )
    return result


def phrases(track: Any, kind: PhraseKind, extra: int = 0) -> list[list[int]]:
    """Start and length of phrases, without the tick that readers may add."""
    return sorted([p.tick, p.length - extra] for p in track.phrases if p.kind is kind)


def compare(folder: Path, theirs: dict[str, Any]) -> tuple[list[tuple[str, str]], Counter[str]]:
    """List the differences in one song, as a kind and a description."""
    try:
        song = cg.load(folder)
    except Exception as error:
        same = "error" in theirs
        return ([] if same else [("only we fail", repr(error))]), Counter()
    if "error" in theirs:
        return [("only scan-chart fails", theirs["error"])], Counter()

    found = []
    ours = {key: track for key, track in song.tracks.items() if track.notes}
    seen = set()
    for other in theirs["tracks"]:
        if not other["notes"]:
            continue
        key = cg.TrackKey(
            cg.Instrument[INSTRUMENTS[other["instrument"]]],
            cg.Difficulty[other["difficulty"].upper()],
        )
        seen.add(key)
        name = f"{key.difficulty.name} {key.instrument.name}"
        track = ours.get(key)
        if track is None:
            found.append(("track missing here", name))
            continue
        drums = key.instrument is cg.Instrument.DRUMS
        mine = drum_notes(track) if drums else fret_notes(track, song.tempo_map)
        for group in other["notes"]:
            hidden = DISCO_NO_FLIP
            if track.drum_kit is not DrumKit.FOUR_LANE_PRO:
                hidden |= DISCO  # It only matters on pro drums.
            group[1] = sorted([kind, length, flags & ~hidden] for kind, length, flags in group[1])
        for a, b in zip(mine, other["notes"], strict=False):
            if a != b:
                what = "note position"
                if a[0] == b[0]:
                    what = "note lanes"
                    if [n[0] for n in a[1]] == [n[0] for n in b[1]]:
                        same = [n[1] for n in a[1]] == [n[1] for n in b[1]]
                        what = "note flags" if same else "note length"
                found.append(
                    (("drum " if drums else "fret ") + what, f"{name}: ours {a}, theirs {b}")
                )
                break
        else:
            if len(mine) != len(other["notes"]):
                found.append(("note count", f"{name}: {len(mine)} and {len(other['notes'])}"))
        for label, kind, extra in (
            ("starPower", PhraseKind.STAR_POWER, 0),
            ("solos", PhraseKind.SOLO, 0),
            ("fills", PhraseKind.DRUM_ACTIVATION, 1),
        ):
            a = phrases(track, kind, extra)
            # A phrase with no length covers its own tick.
            b = sorted([tick, max(length, 1 - extra)] for tick, length in other[label])
            if a != b and (label != "fills" or drums):
                odd = [item for item in a + b if (item in a) != (item in b)][:3]
                found.append((label, f"{name}: ours {len(a)}, theirs {len(b)}, e.g. {odd}"))
    found += [
        ("track missing there", f"{k.difficulty.name} {k.instrument.name}")
        for k in ours.keys() - seen
    ]

    counts: Counter[str] = Counter()
    their_issues = Counter(
        (kind, INSTRUMENTS.get(instrument or "", ""), (difficulty or "").upper())
        for kind, instrument, difficulty, _ in theirs["issues"]
    )
    our_issues: Counter[tuple[str, str, str]] = Counter()
    for problem in validate(song):
        if problem.code in _EXTRA_CODES:
            continue
        kind = "".join(w.capitalize() for w in problem.code.split("-"))
        kind = kind[0].lower() + kind[1:]
        difficulty, _, instrument = (problem.source or "").partition(" ")
        our_issues[kind, instrument, difficulty] += 1
    for kind, _, _ in their_issues:
        counts[kind] += 1
    for item in their_issues.keys() | our_issues.keys():
        if their_issues[item] != our_issues[item]:
            found.append(
                (
                    f"issue {item[0]}",
                    f"{item[2]} {item[1]}: ours {our_issues[item]}, theirs {their_issues[item]}",
                )
            )
    folder_problems = validate_folder(folder)
    ours_files: Counter[str] = Counter()
    for problem in folder_problems:
        if problem.code not in _SEVERITIES or "background" in problem.code:
            continue
        first, *rest = problem.code.split("-")
        code = first + "".join(word.capitalize() for word in rest)
        key = re.search(r'"(\w+)"', problem.message)
        ours_files[f"{code} {key[1]}" if key and code.endswith("Value") else code] += 1
    theirs_files = Counter(theirs["folderIssues"])
    theirs_files.update(f"{kind} {key}" for kind, key in theirs["metadataIssues"])
    counts.update(name.split()[0] for name in theirs_files)
    for name in ours_files.keys() | theirs_files.keys():
        if ours_files[name] != theirs_files[name]:
            text = f"{name}: ours {ours_files[name]}, theirs {theirs_files[name]}"
            found.append((f"file issue {name.split()[0]}", text))
    return found, counts


def run_scan_chart(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Run scan-chart on some songs."""
    done = subprocess.run(
        ["node", str(HERE / "dump.mjs")],
        input=json.dumps(items).encode(),
        capture_output=True,
        check=False,
    )
    if done.returncode:
        raise SystemExit(done.stderr.decode(errors="replace")[-2000:])
    return [json.loads(line) for line in done.stdout.decode().splitlines()]


def main() -> None:
    """Compare a sample of songs, and summarise the differences."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+")
    parser.add_argument("--songs", type=int, default=300, help="how many from each folder")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--examples", type=int, default=2)
    options = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

    entries = []
    for root in options.folders:
        found = [e for e in cg.library.scan(root) if e.path.stem.lower() == "notes" and e.metadata]
        entries += random.Random(options.seed).sample(found, min(options.songs, len(found)))
    items = [
        {"folder": str(entry.path.parent), "modifiers": modifiers(entry.metadata)}
        for entry in entries
        if entry.metadata
    ]
    parts = [items[start::4] for start in range(4)]
    with ThreadPoolExecutor(4) as pool:
        results = [line for part in pool.map(run_scan_chart, parts) for line in part]

    songs: Counter[str] = Counter()
    issues: Counter[str] = Counter()
    examples = defaultdict(list)
    clean = 0
    folders = [Path(theirs["folder"]) for theirs in results]
    with ProcessPoolExecutor(4) as pool:
        compared = list(pool.map(compare, folders, results, chunksize=8))
    for folder, (found, counts) in zip(folders, compared, strict=True):
        issues += counts
        clean += not found
        for kind in {kind for kind, _ in found}:
            songs[kind] += 1
        for kind, text in found:
            if len(examples[kind]) < options.examples:
                examples[kind].append(f"{folder.name[:40]}: {text}"[:330])
    print(f"{len(results)} songs, {clean} with no differences")
    for kind, count in songs.most_common():
        print(f"\n{count:5} {kind}", *examples[kind], sep="\n        ")
    print("\nIssues scan-chart found:", dict(issues.most_common()))


if __name__ == "__main__":
    main()
