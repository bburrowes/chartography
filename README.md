# chartography

Load, analyse and draw rhythm game charts for Clone Hero and YARG.

> **Status: early.** Loading `.chart` and `.mid` files with their `song.ini`
> works, and so does converting between ticks, seconds and measures. Scores, star
> cutoffs, star power paths, average multipliers, note statistics and drawing work
> for drums and fretted instruments. Library scanning and validation are declared
> and documented, but raise `NotImplementedError`.

## Setup

```
uv sync --all-extras
```

Drawing needs Pillow, which is in the optional `viz` extra. Everything else works without it.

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
for number, page in enumerate(render_path(track, song.tempo_map, path, song=song), start=1):
    page.save(f"path-{number}.png")
```

## How it fits together

```
file -> chartography.io -> Song -> chartography.analysis / chartography.viz
```

- `model`: the data types. Positions are stored in ticks; `TempoMap` converts to seconds.
- `io`: readers. All differences between `.chart` and `.mid` are handled here.
- `analysis`: HOPO resolution, stats, scoring, star power and validation.
- `viz`: highway, star power path and density images.
- `library`: scanning folders of songs.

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

To test against real songs, set `CHARTOGRAPHY_CORPUS` to one or more folders
separated by `;` on Windows or `:` elsewhere. A fixed sample is used unless
`CHARTOGRAPHY_CORPUS_FULL=1` is also set. Songs are only read, never changed.
