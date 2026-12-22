import struct
from pathlib import Path

import pytest

from chartography import Severity
from chartography.analysis._images import image_size
from chartography.analysis.files import _SEVERITIES, validate_folder
from chartography.library import check, scan

NOTES = "\n".join(f"  {tick * 480} = N 0 0" for tick in range(1, 9))
CHART = f"""[Song]
{{
  Resolution = 192
}}
[SyncTrack]
{{
  0 = B 150000
}}
[Events]
{{
  0 = E "section Intro"
}}
[ExpertSingle]
{{
{NOTES}
}}"""
INI = """[song]
name = Example
artist = Someone
album = Songs
genre = Rock
year = 2026
charter = Them
diff_guitar = 3
"""


def png(width: int, height: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", width, height) + b"\x08" * 9


def jpeg(width: int, height: int) -> bytes:
    app = b"\xff\xe0" + struct.pack(">H", 16) + bytes(14)
    tables = b"\xff\xff\xc4" + struct.pack(">H", 5) + bytes(3)  # Not a frame.
    frame = b"\xff\xc2" + struct.pack(">HBHH", 17, 8, height, width) + bytes(10)
    return b"\xff\xd8" + app + tables + frame


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A song with nothing wrong."""
    (tmp_path / "notes.chart").write_text(CHART)
    (tmp_path / "song.ini").write_text(INI)
    (tmp_path / "album.png").write_bytes(png(512, 512))
    (tmp_path / "song.ogg").touch()
    return tmp_path


def codes(folder: Path) -> list[str]:
    return [problem.code for problem in validate_folder(folder)]


def test_a_good_folder_has_no_problems(folder: Path) -> None:
    (folder / "background.jpg").write_bytes(jpeg(1920, 1080))
    (folder / "video.webm").touch()
    (folder / "notes.txt").touch()
    assert validate_folder(folder) == []


def test_not_a_folder(folder: Path) -> None:
    with pytest.raises(NotADirectoryError):
        validate_folder(folder / "notes.chart")


# --- Images


@pytest.mark.parametrize("make", [png, jpeg])
def test_image_sizes(tmp_path: Path, make: object) -> None:
    path = tmp_path / "image"
    path.write_bytes(make(1920, 1080))  # type: ignore[operator]
    assert image_size(path) == (1920, 1080)


@pytest.mark.parametrize("data", [b"", b"GIF89a", png(1, 1)[:20], jpeg(1, 1)[:26], b"\xff\xd8"])
def test_unreadable_images(tmp_path: Path, data: bytes) -> None:
    path = tmp_path / "image"
    path.write_bytes(data)
    assert image_size(path) is None


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (2560, 1440)])
def test_allowed_backgrounds(folder: Path, size: tuple[int, int]) -> None:
    (folder / "background.png").write_bytes(png(*size))
    assert codes(folder) == []


@pytest.mark.parametrize(
    "size", [(1919, 1080), (1920, 1200), (3840, 2160), (720, 1280), (854, 480), (1600, 900)]
)
def test_other_backgrounds_are_problems(folder: Path, size: tuple[int, int]) -> None:
    (folder / "background.png").write_bytes(png(*size))
    (problem,) = validate_folder(folder)
    assert (problem.code, problem.source) == ("background-size", "background.png")
    assert problem.severity is Severity.INFO
    assert _SEVERITIES["background-size"] is _SEVERITIES["album-art-size"]
    assert _SEVERITIES["bad-background"] is _SEVERITIES["bad-album-art"]
    assert f"{size[0]}x{size[1]}" in problem.message


def test_every_background_is_checked(folder: Path) -> None:
    (folder / "background.png").write_bytes(png(1920, 1080))
    (folder / "background1.JPG").write_bytes(jpeg(800, 600))
    (folder / "background2.png").write_bytes(b"not an image")
    (folder / "highway.png").write_bytes(png(512, 1024))
    found = [(problem.code, problem.source) for problem in validate_folder(folder)]
    assert found == [("background-size", "background1.JPG"), ("bad-background", "background2.png")]


def test_album_art(folder: Path) -> None:
    (folder / "album.png").write_bytes(png(500, 500))
    assert codes(folder) == []
    (folder / "album.png").write_bytes(png(600, 600))
    assert codes(folder) == ["album-art-size"]
    (folder / "album.png").write_bytes(b"not an image")
    assert codes(folder) == ["bad-album-art"]
    (folder / "album.png").write_bytes(png(512, 512))
    (folder / "album.jpg").write_bytes(jpeg(512, 512))
    assert codes(folder) == ["multiple-album-art"]
    (folder / "album.png").unlink()
    (folder / "album.jpg").unlink()
    assert codes(folder) == ["no-album-art"]


# --- Audio, video and charts


def test_audio(folder: Path) -> None:
    (folder / "drums_1.opus").touch()
    (folder / "song.mp3").touch()
    (folder / "my mix.wav").touch()
    assert codes(folder) == ["invalid-audio", "multiple-audio"]
    for name in ("song.ogg", "song.mp3", "drums_1.opus", "my mix.wav"):
        (folder / name).unlink()
    (folder / "preview.ogg").touch()
    assert codes(folder) == ["no-audio"]


def test_video(folder: Path) -> None:
    (folder / "video.mp4").touch()
    assert codes(folder) == ["bad-video"]
    (folder / "video.webm").touch()
    assert codes(folder) == ["bad-video", "multiple-video"]


def test_chart_files(folder: Path) -> None:
    (folder / "old.chart").write_text(CHART)
    assert codes(folder) == ["invalid-chart", "multiple-chart"]
    (folder / "old.chart").unlink()
    (folder / "notes.chart").write_text("nothing useful")
    assert codes(folder) == ["bad-chart"]
    (folder / "notes.chart").unlink()
    assert codes(folder) == ["no-chart"]


def test_problems_in_the_chart_are_included(folder: Path) -> None:
    (folder / "notes.chart").write_text(
        CHART.replace(NOTES, f"{NOTES}\n  480 = S 2 1\n  500 = S 2 1")
    )
    (problem,) = validate_folder(folder)
    assert (problem.code, problem.tick) == ("empty-star-power", 500)


# --- song.ini


def ini_problems(folder: Path, text: str) -> list[tuple[str, str]]:
    (folder / "song.ini").write_text(text)
    return [(problem.severity.name, problem.message) for problem in validate_folder(folder)]


def test_missing_values(folder: Path) -> None:
    found = ini_problems(folder, INI.replace("Someone", "").replace("Rock", "0"))
    assert found == [("ERROR", '"artist" is missing'), ("INFO", '"genre" is missing')]
    assert ini_problems(folder, INI.replace("charter", "frets")) == []


def test_difficulties_should_match_the_chart(folder: Path) -> None:
    text = INI.replace("diff_guitar = 3", "diff_guitar = -1\ndiff_bass = 2\ndiff_drums = -1")
    assert ini_problems(folder, text) == [
        ("INFO", '"diff_guitar" is missing'),
        ("INFO", '"diff_bass" is set, but that instrument is not charted'),
    ]


def test_invalid_values(folder: Path) -> None:
    text = INI + "delay = 1.5\nmultiplier_note = 100\npro_drums = True\nfive_lane_drums = 1\n"
    assert {severity for severity, _ in ini_problems(folder, text)} == {"WARNING"}
    assert len(ini_problems(folder, text)) == 3
    assert ini_problems(folder, INI + "delay = 20.0\nmultiplier_note = 116\n") == []


def test_damaged_ini(folder: Path) -> None:
    (folder / "song.ini").write_text(INI + "a stray line\n; a comment\n")
    assert codes(folder) == ["bad-ini-line"]
    (folder / "song.ini").write_text(INI.replace("[song]", "[song] ="))
    assert codes(folder) == ["bad-ini-line", "invalid-metadata"]
    (folder / "song.ini").unlink()
    assert codes(folder) == ["no-metadata"]


def test_ini_names(folder: Path) -> None:
    # Windows keeps folder settings in desktop.ini, so unlike scan-chart that is ignored.
    (folder / "desktop.ini").write_text("[.ShellClassInfo]")
    assert codes(folder) == []
    (folder / "other.ini").write_text("[x]")
    assert codes(folder) == ["invalid-ini", "multiple-ini-files"]


# --- Whole library


def test_checking_a_library(folder: Path) -> None:
    (folder / "background.png").write_bytes(png(1, 1))
    (result,) = check(scan(folder), workers=1)
    assert result.value is not None
    assert [problem.code for problem in result.value] == ["background-size"]


def test_every_code_has_a_severity() -> None:
    assert all(isinstance(severity, Severity) for severity in _SEVERITIES.values())
