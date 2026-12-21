from pathlib import Path

import pytest

from chartography import ChartError, Difficulty, Instrument, Song, TrackKey, load
from chartography.io import choose_chart, load_metadata
from chartography.library import SongEntry, measure, scan

GUITAR = TrackKey(Instrument.GUITAR, Difficulty.EXPERT)
CHART = '[Song]\n{{\n  Name = "{name}"\n  Resolution = 192\n}}\n[ExpertSingle]\n{{\n{notes}\n}}'


def add_song(folder: Path, name: str, notes: int = 1, *, file: str = "notes.chart") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    lines = "\n".join(f"  {tick * 192} = N 0 0" for tick in range(notes))
    (folder / file).write_text(CHART.format(name=name, notes=lines), encoding="utf-8")


@pytest.fixture
def songs(tmp_path: Path) -> Path:
    add_song(tmp_path / "b", "Second", 2)
    add_song(tmp_path / "a", "First", 1)
    add_song(tmp_path / "pack" / "c", "Third", 3)
    add_song(tmp_path / "pack" / "c", "Not this one", file="old.chart")
    (tmp_path / "pack" / "c" / "Song.INI").write_text("[song]\nartist = Someone")
    (tmp_path / "damaged").mkdir()
    (tmp_path / "damaged" / "notes.chart").write_text("nothing useful")
    (tmp_path / "fake").mkdir()
    (tmp_path / "fake" / "notes.mid").write_text("nothing useful")
    (tmp_path / "pictures").mkdir()
    (tmp_path / "pictures" / "album.png").touch()
    return tmp_path


def count_notes(song: Song) -> int:
    return len(song.tracks[GUITAR].notes)


def fail(song: Song) -> int:
    raise TypeError("a mistake")


def test_scan_finds_one_chart_in_each_folder(songs: Path) -> None:
    entries = {entry.path.relative_to(songs).as_posix(): entry for entry in scan(songs)}
    assert list(entries) == [
        "a/notes.chart",
        "b/notes.chart",
        "damaged/notes.chart",
        "fake/notes.mid",
        "pack/c/notes.chart",
    ]
    third = entries["pack/c/notes.chart"].metadata
    assert third is not None
    assert (third.name, third.artist) == ("Third", "Someone")
    for name in ("damaged/notes.chart", "fake/notes.mid"):
        assert entries[name].metadata is None
        assert isinstance(entries[name].error, ChartError)


def test_scan_checks_its_arguments_at_once(tmp_path: Path) -> None:
    with pytest.raises(NotADirectoryError):
        scan(tmp_path / "missing")
    with pytest.raises(ValueError, match="workers"):
        scan(tmp_path, workers=0)
    assert list(scan(tmp_path)) == []


def test_scan_can_stop_early(songs: Path) -> None:
    entry = next(scan(songs, workers=1))
    assert entry.metadata is not None and entry.metadata.name == "First"
    assert count_notes(entry.load()) == 1


def test_measure_keeps_order_and_reports_errors(songs: Path) -> None:
    results = list(measure(scan(songs), count_notes, tracks=[GUITAR], workers=2))
    assert [result.value for result in results] == [1, 2, None, None, 3]
    assert [result.error is None for result in results] == [True, True, False, False, True]


def test_measure_reports_mistakes_in_the_function(songs: Path) -> None:
    entry = SongEntry(songs / "a" / "notes.chart")
    (result,) = measure([entry], fail, workers=1)
    assert str(result.error) == "TypeError: a mistake"
    with pytest.raises(ValueError, match="workers"):
        measure([entry], fail, workers=0)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_metadata_matches_a_full_load(tmp_path: Path, encoding: str) -> None:
    lines = "\n".join(f"  {tick} = N 0 0" for tick in range(3000))
    text = CHART.format(name="Motörhead", notes=lines)
    (tmp_path / "notes.chart").write_text(text, encoding=encoding)
    assert load_metadata(tmp_path) == load(tmp_path).metadata
    assert load_metadata(tmp_path).name == "Motörhead"


def test_metadata_when_the_song_section_is_not_first(tmp_path: Path) -> None:
    lines = "\n".join(f"  {tick} = N 0 0" for tick in range(3000))
    song = '[Song]\n{\n  Name = "Late"\n  Resolution = 192\n}'
    (tmp_path / "notes.chart").write_text(f"[ExpertSingle]\n{{\n{lines}\n}}\n{song}")
    assert load_metadata(tmp_path).name == "Late"


def test_choosing_a_chart() -> None:
    assert choose_chart(["2x.mid", "Notes.MID", "original.mid"]) == "Notes.MID"
    assert choose_chart(["notes.mid", "notes.chart"]) == "notes.chart"
    assert choose_chart(["Song [N].chart", "Song [Y].chart"]) == "Song [Y].chart"
    assert choose_chart(["song.ini", "guitar.ogg"]) is None
