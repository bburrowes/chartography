# chartography

Load, analyse and draw rhythm game charts for Clone Hero and YARG.

> **Status: early.** Loading `.chart` and `.mid` files with their `song.ini`
> works, and so does converting between ticks, seconds and measures. Scores, star
> cutoffs, star power paths, average multipliers, note statistics and drawing work
> for drums and fretted instruments. So do checking charts for mistakes, working
> through a whole library, and standardising packs before release. Vocals are loaded, but not scored or drawn.

## Install

```
pip install chartography          # or: uv add chartography
pip install "chartography[viz]"   # with drawing
```

Drawing needs Pillow, which is in the optional `viz` extra. Everything else has no
dependencies. Python 3.11 or later.

To work on chartography itself, clone it and run `uv sync --all-extras`.

## Intended use

```python
import chartography as cg
from chartography.analysis import starpower
from chartography.viz import render_path

song = cg.load("path/to/song folder")
track = song.tracks[cg.TrackKey(cg.Instrument.GUITAR, cg.Difficulty.EXPERT)]

for instrument, result in starpower.average_multipliers(song).items():
    print(instrument.name, result.average)

# Clone Hero's rules are the default. YARG's differ, most of all for bass.
yarg = starpower.average_multipliers(song, rules=cg.YARG)

path = starpower.optimize(track, song.tempo_map)
print(path.notation, path.total_score)  # The score includes solo bonuses; averages leave them out.
for number, page in enumerate(render_path(track, song.tempo_map, path, song=song), start=1):
    page.save(f"path-{number}.png")
```

### A whole library

```python
import chartography as cg
from chartography.analysis.starpower import average_multiplier

DRUMS = cg.TrackKey(cg.Instrument.DRUMS, cg.Difficulty.EXPERT)


def drum_multiplier(song):
    return average_multiplier(song.tracks[DRUMS], song.tempo_map).average


if __name__ == "__main__":  # Needed, because measure() starts other processes.
    songs = cg.library.scan("D:/Songs")
    results = [r for r in cg.library.measure(songs, drum_multiplier, tracks=[DRUMS]) if r.value]
    for result in sorted(results, key=lambda r: r.value, reverse=True)[:10]:
        print(f"{result.value:.3f}", result.entry.metadata.name)
```

Songs without that track give a result with `error` set.

### Checking for mistakes

```python
from chartography.analysis.files import validate_folder

for problem in validate_folder("path/to/song folder"):
    print(problem.severity.name, problem.source, problem.message)
```

This checks the chart, `song.ini`, audio names, album art, video and background images.
`library.check()` does the same for many songs. To check only a loaded chart, use
`chartography.analysis.validation.validate(song)`.

### Standardising a pack before release

For charters preparing their own songs. **Do not edit charts that are already released:**
games would treat the edited copy as a different song, with its own leaderboard.

```python
from functools import partial

import chartography as cg
from chartography.edit import edit_ini, mark_explicit, resize_images

if __name__ == "__main__":
    for step in (
        partial(edit_ini, changes={"icon": "mypack", "charter": "Me"}),
        partial(mark_explicit, mark_clean=True),
        resize_images,
    ):
        for result in cg.library.edit(cg.library.scan("My pack"), step):
            if result.error:
                print(result.entry.path, result.error)
            for change in result.value or []:
                print(change)
                change.save(backup="My pack backup")
```

Leave out the `save` line to only see what would change. Lines that are not changed stay
exactly as they are.

- `edit_ini` sets, adds or removes any value in `song.ini`. With `create=True`, it makes a
  `song.ini` for a song that has none, starting from what the chart says.
- `edit_chart` changes, adds or removes events in a `.chart` file. With `create=True`, it can
  also add sections for new difficulties.
- `edit_midi` does the same for notes and text in a `.mid` file. Tempo, time signatures and
  SysEx events are kept as they are. If a pack has both formats, check `path.suffix` of each
  `scan` entry to choose between the two.
- `resize_image` and `resize_images` fix album art and backgrounds, by cropping, padding or
  stretching.
- `replace_image` puts new album art or a new background in a song folder, at the right
  size, keeping the name and format of the image it replaces.
- `mark_explicit` sets `explicit_lyrics` when the lyrics have strong profanity or slurs. The
  list of slurs is part of this package, so no internet connection is needed. It is kept
  masked, so its words are not readable in the package's files, and is unmasked in memory
  when needed. Nothing is downloaded or saved.

## How it fits together

```
file -> chartography.io -> Song -> chartography.analysis / chartography.viz
```

- `model`: the data types. Positions are stored in ticks; `TempoMap` converts to seconds.
- `io`: readers. All differences between `.chart` and `.mid` are handled here.
- `analysis`: HOPO resolution, stats, scoring, star power and validation.
- `viz`: highway, star power path and density images.
- `library`: scanning folders of songs.
- `edit`: planning and saving changes to song files.

Data that applies to the whole song is on `Song`, data for one instrument and
difficulty is on `Track`, and flags for one note are on the note.

## Development

```
uv run pytest
uv run mypy
uv run ruff check
uv run pdoc -d google chartography            # browse the API reference
uv run pdoc -d google chartography -o site    # write it as HTML
```

To compare chart reading and mistake checking with scan-chart, which needs
Node.js, see [tools/scan_chart/compare.py](https://github.com/bburrowes/chartography/blob/main/tools/scan_chart/compare.py).

To test against real songs, set `CHARTOGRAPHY_CORPUS` to one or more folders
separated by `;` on Windows or `:` elsewhere. Only official charts are used, because
they never change. They are found by the MD5 of the chart file, so the folders can
be laid out in any way, and other charts in them are ignored. The list of official
charts is in [tests/data/official_charts.json](https://github.com/bburrowes/chartography/blob/main/tests/data/official_charts.json); remake
it with `uv run python tools/official_charts.py <folder of games>`. A fixed sample is
loaded unless `CHARTOGRAPHY_CORPUS_FULL=1` is also set. Songs are only read, never
changed.

## Credits

- [scan-chart](https://github.com/Geomitron/scan-chart) by Geomitron (MIT licence), the
  library behind [Bridge](https://github.com/Geomitron/Bridge). `validate()` and
  `validate_folder()` are ports of its checks, and the chart readers follow its rules, which match Clone Hero's.
- [GuitarGame_ChartFormats](https://github.com/TheNathannator/GuitarGame_ChartFormats) by
  TheNathannator, for documenting the file formats.
- [profanity-list](https://github.com/dsojevic/profanity-list) by David Sojevic (MIT licence),
  for the list of slurs that `mark_explicit` uses, included masked; see THIRD_PARTY_NOTICES.md.
- [CHOpt](https://github.com/GenericMadScientist/CHOpt) by GenericMadScientist, for showing
  how Clone Hero scores and star power work. No code is copied from it.

## License

MIT. See [LICENSE](https://github.com/bburrowes/chartography/blob/main/LICENSE). The checks ported from scan-chart keep its MIT
notice, in [THIRD_PARTY_NOTICES.md](https://github.com/bburrowes/chartography/blob/main/THIRD_PARTY_NOTICES.md); both files are also in
the package.
