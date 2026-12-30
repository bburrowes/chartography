import os
from collections.abc import Iterable
from functools import partial
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from chartography import ChartError, library, load
from chartography.edit import (
    ChartEvent,
    FileEdit,
    edit_chart,
    edit_ini,
    replace_image,
    resize_image,
    resize_images,
)
from chartography.edit.files import _long
from chartography.io import read_ini

INI = (
    b"\xef\xbb\xbf[song]\r\nName = Example\r\nicon=\r\n  year = 1998  \r\nodd line\r\n"
    b"pro_drums = 1\r\n"
)
CHART = b"""[Song]
{
  Name = "Example"
  Resolution = 192
  Player2 = bass
}
[SyncTrack]
{
  0 = TS 4
  0 = B 120000
}
[Events]
{
  768 = E "section Solo_1"
}
[ExpertSingle]
{
  0 = N 0 0
  192 = N 1 96
  192 = N 9 0
  this is damaged
  384 = N 2 0
}
"""


@pytest.fixture
def song(tmp_path: Path) -> Path:
    folder = tmp_path / "pack" / "song"
    folder.mkdir(parents=True)
    (folder / "song.ini").write_bytes(INI)
    (folder / "notes.chart").write_bytes(CHART)
    return folder


def picture(path: Path, size: tuple[int, int], kind: str = "PNG", mode: str = "RGB") -> None:
    Image.new(mode, size).save(path, kind)


# --- song.ini


def test_only_the_wanted_values_change(song: Path) -> None:
    edit = edit_ini(song, {"YEAR": 1999, "icon": "mine", "explicit_lyrics": True})
    assert edit.after == (
        b"\xef\xbb\xbf[song]\r\nName = Example\r\nicon= mine\r\n  year = 1999  \r\nodd line\r\n"
        b"pro_drums = 1\r\nexplicit_lyrics = True\r\n"
    )
    assert edit.changes == (
        "icon: '' -> 'mine'",
        "year: '1998' -> '1999'",
        "explicit_lyrics: added as 'True'",
    )
    assert (song / "song.ini").read_bytes() == INI  # Not saved yet.


def test_values_that_are_already_right_are_left_alone(song: Path) -> None:
    assert not edit_ini(song, {"pro_drums": True, "name": "Example", "missing": None}).changed


def test_removing_a_value(song: Path) -> None:
    edit = edit_ini(song, {"year": None})
    assert edit.after == INI.replace(b"  year = 1998  \r\n", b"")


@pytest.mark.parametrize("encoding", ["utf-16", "cp1252", "utf-8"])
def test_encodings_are_kept(song: Path, encoding: str) -> None:
    text = "[Song]\nname = Bj\u00f6rk\nartist = x\n\n[other]\nname = y\n"
    (song / "song.ini").write_bytes(text.encode(encoding))
    edit = edit_ini(song, {"artist": "M\u00f6tley", "new": 1})
    wanted = text.replace("artist = x\n", "artist = M\u00f6tley\nnew = 1\n")
    assert edit.after.decode(encoding) == wanted
    assert read_ini(edit.after).artist == "M\u00f6tley"


def test_letters_the_encoding_does_not_have_are_refused(song: Path) -> None:
    (song / "song.ini").write_bytes("[song]\nname = Bj\u00f6rk".encode("cp1252"))
    assert edit_ini(song, {"year": 1}).after == b"[song]\nname = Bj\xf6rk\nyear = 1\n"
    with pytest.raises(ChartError, match="encoding"):
        edit_ini(song, {"name": "\u97f3"})


@pytest.mark.parametrize("changes", [{"a=b": 1}, {"": 1}, {"name": "two\nlines"}])
def test_values_that_could_not_be_read_back_are_refused(
    song: Path, changes: dict[str, str]
) -> None:
    with pytest.raises(ValueError):
        edit_ini(song, changes)


def test_missing_or_damaged_ini(song: Path) -> None:
    (song / "song.ini").write_bytes(b"name = x")
    with pytest.raises(ChartError):
        edit_ini(song, {"year": 1})
    (song / "song.ini").unlink()
    with pytest.raises(FileNotFoundError):
        edit_ini(song, {"year": 1})


def test_a_missing_ini_can_be_created_from_the_chart(song: Path) -> None:
    (song / "song.ini").unlink()
    chart = CHART.replace(b'  Name = "Example"\n', b'  Name = "Example"\n  Offset = 0.5\n')
    (song / "notes.chart").write_bytes(chart)
    edit = edit_ini(song, {"icon": "pack", "name": "Other"}, create=True)
    assert edit.creates and edit.changed and edit.path == song / "song.ini"
    assert edit.after == b"[song]\r\nname = Other\r\ndelay = 500\r\nicon = pack\r\n"
    assert edit.changes[0] == "song.ini: created from the chart"
    edit.save(backup=song.parent / "backup")
    assert read_ini((song / "song.ini").read_bytes()).name == "Other"
    assert not (song.parent / "backup").exists()  # There was nothing to copy.


def test_create_is_ignored_when_there_is_an_ini(song: Path) -> None:
    assert edit_ini(song, {"year": 1}, create=True) == edit_ini(song, {"year": 1})
    assert not edit_ini(song, {"year": 1998}, create=True).changed


def test_an_ini_for_a_midi_chart_starts_empty(tmp_path: Path) -> None:
    (tmp_path / "notes.mid").write_bytes(b"MThd\x00\x00\x00\x06\x00\x01\x00\x00\x01\xe0")
    assert edit_ini(tmp_path, {"name": "x"}, create=True).after == b"[song]\r\nname = x\r\n"
    assert edit_ini(tmp_path, {}, create=True).after == b"[song]\r\n"


def test_an_ini_is_not_created_without_a_chart(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        edit_ini(tmp_path, {"name": "x"}, create=True)


def test_a_new_file_that_appeared_meanwhile_is_not_overwritten(song: Path) -> None:
    (song / "song.ini").unlink()
    edit = edit_ini(song, {"year": 1}, create=True)
    (song / "song.ini").write_bytes(b"[song]\nname = Other")
    with pytest.raises(ChartError, match="was made after"):
        edit.save()
    assert (song / "song.ini").read_bytes() == b"[song]\nname = Other"


# --- .chart


def test_changing_events_keeps_every_other_line(song: Path) -> None:
    def change(event: ChartEvent) -> ChartEvent | None:
        if event.kind == "E":
            return event.with_text(event.text.replace("_", " "))
        return None if event.value == "9 0" else event

    edit = edit_chart(song, change)
    wanted = CHART.replace(b"Solo_1", b"Solo 1").replace(b"  192 = N 9 0\n", b"")
    assert edit.after == wanted
    assert edit.changes[1] == "[ExpertSingle] 192 = N 9 0 -> removed"


def test_moved_and_added_events_are_put_in_order(song: Path) -> None:
    def move(event: ChartEvent) -> ChartEvent | Iterable[ChartEvent]:
        if event.section == "ExpertSingle" and event.tick == 0:
            return [event, ChartEvent(event.section, 300, "N", "4 0")]
        return event

    extra = [ChartEvent("ExpertSingle", 200, "S", "2 100")]
    after = edit_chart(song, move, add=extra).after.decode()
    lines = [line.strip() for line in after.split("[ExpertSingle]")[1].splitlines()]
    assert lines[2:-1] == [
        "0 = N 0 0",
        "192 = N 1 96",
        "192 = N 9 0",
        "this is damaged",
        "200 = S 2 100",
        "300 = N 4 0",
        "384 = N 2 0",
    ]


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
@pytest.mark.parametrize("ending", [True, False])
def test_new_sections_go_at_the_end(song: Path, newline: bytes, ending: bool) -> None:
    path = song / "notes.chart"
    before = (CHART if ending else CHART.rstrip()).replace(b"\n", newline)
    path.write_bytes(before)
    notes = [
        ChartEvent("HardSingle", 384, "N", "2 0"),
        ChartEvent("HardSingle", 0, "N", "0 96"),
        ChartEvent("EasySingle", 0, "N", "1 0"),
    ]
    edit = edit_chart(path, add=notes, create=True)
    added = b"[HardSingle]\n{\n  0 = N 0 96\n  384 = N 2 0\n}\n[EasySingle]\n{\n  0 = N 1 0\n}\n"
    assert edit.after == before + (b"" if ending else newline) + added.replace(b"\n", newline)
    assert edit.changes == (
        "[HardSingle] added with 2 events",
        "[EasySingle] added with 1 events",
    )


def test_new_sections_have_to_be_asked_for(song: Path) -> None:
    path = song / "notes.chart"
    with pytest.raises(ValueError, match="no section called 'HardSingle'"):
        edit_chart(path, add=[ChartEvent("HardSingle", 0, "N", "0 0")])
    for name in ("", " HardSingle", "Hard]Single", "Hard\nSingle"):
        with pytest.raises(ValueError):
            edit_chart(path, add=[ChartEvent(name, 0, "N", "0 0")], create=True)


def test_creating_adds_to_a_section_that_exists(song: Path) -> None:
    path = song / "notes.chart"
    event = ChartEvent("ExpertSingle", 480, "N", "3 0")
    edit = edit_chart(path, add=[event], create=True)
    assert edit.after == edit_chart(path, add=[event]).after


def test_changing_the_header(song: Path) -> None:
    header = {"Name": "New", "Player2": "rhythm", "Charter": "Me", "Offset": 0}
    edit = edit_chart(song, header=header)
    after = edit.after.decode()
    assert '  Name = "New"\n  Resolution = 192\n  Player2 = rhythm\n  Charter = "Me"\n' in after
    assert "  Offset = 0\n}\n[SyncTrack]" in after


def test_changes_that_would_break_the_chart_are_refused(song: Path) -> None:
    with pytest.raises(ChartError):
        edit_chart(song, header={"Resolution": None})
    with pytest.raises(ValueError, match="no section"):
        edit_chart(song, add=[ChartEvent("HardSingle", 0, "N", "0 0")])
    with pytest.raises(ValueError, match="negative"):
        edit_chart(song, add=[ChartEvent("Events", -1, "E", "x")])
    with pytest.raises(ValueError, match="cannot move"):
        edit_chart(song, lambda event: ChartEvent("Events", event.tick, event.kind, event.value))
    (song / "notes.mid").write_bytes(b"")
    with pytest.raises(ValueError, match="use edit_midi"):
        edit_chart(song)


# --- Saving


def test_saving_with_a_backup_keeps_the_first_original(song: Path, tmp_path: Path) -> None:
    backup = tmp_path / "backup"
    edit_ini(song, {"year": 1}).save(backup=backup)
    edit_ini(song, {"year": 2}).save(backup=backup)
    assert load(song).metadata.year == "2"
    (copy,) = (path for path in backup.rglob("*") if path.is_file())
    assert copy.read_bytes() == INI
    assert copy.parts[-3:] == ("pack", "song", "song.ini")
    assert sorted(item.name for item in song.iterdir()) == ["notes.chart", "song.ini"]


def test_backups_can_have_very_long_paths(song: Path, tmp_path: Path) -> None:
    backup = tmp_path.joinpath(*["a long folder name " + "x" * 80] * 3)
    edit = edit_ini(song, {"year": 1})
    edit.save(backup=backup)
    edit_ini(song, {"year": 2}).save(backup=backup)
    copies = [Path(folder, name) for folder, _, names in os.walk(_long(backup)) for name in names]
    assert [copy.read_bytes() for copy in copies] == [INI]
    assert len(str(copies[0])) > 260


def test_a_file_that_changed_meanwhile_is_not_overwritten(song: Path) -> None:
    edit = edit_ini(song, {"year": 1})
    (song / "song.ini").write_bytes(b"[song]\nname = Other")
    with pytest.raises(ChartError, match="has changed"):
        edit.save()
    assert (song / "song.ini").read_bytes() == b"[song]\nname = Other"


# --- Images


@pytest.mark.parametrize(
    ("name", "size", "expected"),
    [
        ("album.png", (600, 590), (512, 512)),
        ("album.jpg", (100, 300), (512, 512)),
        ("background.png", (1920, 1200), (1920, 1080)),
        ("background2.jpg", (3000, 3000), (2560, 1440)),
        ("background.jpg", (640, 480), (1280, 720)),
    ],
)
@pytest.mark.parametrize("fit", ["crop", "pad", "stretch"])
def test_images_get_the_right_size(
    tmp_path: Path, name: str, size: tuple[int, int], expected: tuple[int, int], fit: str
) -> None:
    kind = "PNG" if name.endswith("png") else "JPEG"
    picture(tmp_path / name, size, kind)
    (edit,) = resize_images(tmp_path, fit=fit)  # type: ignore[arg-type]
    with Image.open(BytesIO(edit.after)) as image:
        assert (image.size, image.format) == (expected, kind)


def test_images_that_are_fine_are_not_touched(tmp_path: Path) -> None:
    picture(tmp_path / "album.png", (500, 500))
    picture(tmp_path / "background.png", (1280, 720))
    picture(tmp_path / "other.png", (10, 10))
    assert resize_images(tmp_path) == []
    with pytest.raises(ValueError, match="size is needed"):
        resize_image(tmp_path / "other.png")
    assert resize_image(tmp_path / "other.png", (20, 20)).changed


def test_animated_images_of_the_right_size_are_left_alone(tmp_path: Path) -> None:
    frames = [Image.new("RGB", (1280, 720), colour) for colour in ("red", "blue")]
    frames[0].save(tmp_path / "background.gif", save_all=True, append_images=frames[1:])
    assert resize_images(tmp_path) == []


def picture_bytes(path: Path) -> tuple[tuple[int, int], str | None]:
    with Image.open(path) as image:
        return image.size, image.format


def test_replacing_album_art_keeps_names_and_formats(tmp_path: Path) -> None:
    source = tmp_path / "new art.png"
    Image.new("RGBA", (900, 600), (255, 0, 0, 128)).save(source)
    song = tmp_path / "song"
    song.mkdir()
    picture(song / "album.jpg", (100, 100), "JPEG")
    picture(song / "album.png", (100, 100))
    edits = replace_image(song, source, "album")
    assert [edit.path.name for edit in edits] == ["album.jpg", "album.png"]
    assert edits[0].changes == ("replaced with new art.png (512x512, crop)",)
    for edit in edits:
        edit.save()
    assert picture_bytes(song / "album.jpg") == ((512, 512), "JPEG")
    assert picture_bytes(song / "album.png") == ((512, 512), "PNG")
    assert sorted(item.name for item in song.iterdir()) == ["album.jpg", "album.png"]


def test_replacing_backgrounds(tmp_path: Path) -> None:
    source = tmp_path / "photo.jpg"
    picture(source, (2000, 1500), "JPEG")
    song = tmp_path / "song"
    song.mkdir()
    picture(song / "background2.png", (10, 10))
    (edit,) = replace_image(song, source, "background", fit="pad")
    assert edit.creates and edit.path.name == "background.jpg"
    edit.save(backup=tmp_path / "backup")
    assert picture_bytes(song / "background.jpg") == ((1920, 1080), "JPEG")
    assert picture_bytes(song / "background2.png") == ((10, 10), "PNG")
    picture(song / "background.webp", (10, 10), "WEBP")
    names = [edit.path.name for edit in replace_image(song, source, "background", size=(64, 36))]
    assert names == ["background.jpg", "background.webp"]


def test_replacing_with_the_same_picture_changes_nothing(tmp_path: Path) -> None:
    source = tmp_path / "art.png"
    picture(source, (512, 512))
    (tmp_path / "song").mkdir()
    for edit in replace_image(tmp_path / "song", source, "album"):
        edit.save()
    assert replace_image(tmp_path / "song", source, "album") == []


def test_replacing_with_bad_arguments(tmp_path: Path) -> None:
    (tmp_path / "bad.png").write_bytes(b"not an image")
    with pytest.raises(ChartError):
        replace_image(tmp_path, tmp_path / "bad.png", "album")
    with pytest.raises(ValueError):
        replace_image(tmp_path, tmp_path / "bad.png", "cover")  # type: ignore[arg-type]
    with pytest.raises(NotADirectoryError):
        replace_image(tmp_path / "missing", tmp_path / "bad.png", "album")


def test_palettes_and_damaged_images(tmp_path: Path) -> None:
    picture(tmp_path / "album.png", (64, 64), mode="P")
    assert resize_image(tmp_path / "album.png").changed
    (tmp_path / "album.png").write_bytes(b"not an image")
    with pytest.raises(ChartError):
        resize_image(tmp_path / "album.png")


# --- Many songs


def twice(folder: Path) -> list[FileEdit]:
    return [edit_ini(folder, {"year": 1}), edit_ini(folder, {"icon": "x"})]


def test_editing_a_pack(song: Path) -> None:
    second = song.parent / "without ini"
    second.mkdir()
    (second / "notes.chart").write_bytes(CHART)
    set_icon = partial(edit_ini, changes={"icon": "pack"})
    good, bad = library.edit(library.scan(song.parent), set_icon, workers=1)
    assert good.value is not None and [edit.path.name for edit in good.value] == ["song.ini"]
    assert bad.value is None and "no song.ini" in str(bad.error)
    good.value[0].save()
    again, _ = library.edit(library.scan(song.parent), set_icon, workers=1)
    assert again.value == []
    clash, _ = library.edit(library.scan(song.parent), twice, workers=1)
    assert "more than once" in str(clash.error)
