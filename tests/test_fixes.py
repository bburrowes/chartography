"""Fixing mistakes: each fix makes ``validate_folder`` stop finding them."""

from pathlib import Path

import pytest
from PIL import Image
from test_midi_reader import body, chunk, header, note, text

from chartography import load
from chartography.analysis.files import validate_folder
from chartography.edit import (
    CHOICES,
    FIX,
    IGNORE,
    SAFE,
    can_fix,
    default_choice,
    options,
    plan_fixes,
)
from chartography.errors import Diagnostic, Severity

# 120 BPM: 192 ticks are half a second, and 40 ms is 15.4 ticks.
CHART = """[Song]
{
  Resolution = 192
}
[SyncTrack]
{
  0 = TS 4
  0 = B 120000
}
[Events]
{
  0 = E "section Intro"
  100 = E "end"
  2000 = E "end"
}
[ExpertSingle]
{
  0 = N 0 96
  100 = N 1 0
  384 = N 2 10
  576 = N 3 0
  576 = N 3 40
  768 = N 5 0
  1000 = S 2 50
  1200 = N 0 0
  1300 = N 9 0
  junk = line
  1400 = E solo
  1500 = E soloend
  1700 = N 4 0
}
"""
INI = "[song]\nname = x\nartist = y\ncharter = z\ndiff_guitar = 4.5\ndiff_bass = 3\nnot a value\n"


def song_folder(tmp_path: Path, chart: str = CHART, ini: str = INI) -> Path:
    folder = tmp_path / "song"
    folder.mkdir()
    (folder / "notes.chart").write_text(chart)
    (folder / "song.ini").write_text(ini)
    (folder / "song.ogg").write_bytes(b"")
    return folder


def codes(folder: Path) -> list[str]:
    return [problem.code for problem in validate_folder(folder)]


def fix(folder: Path, wanted: set[str], choices: dict[str, str] | None = None) -> list[str]:
    """Fix the mistakes of some kinds, save, and give the kinds left."""
    problems = [p for p in validate_folder(folder) if p.code in wanted]
    plan = plan_fixes(folder, problems, choices)
    # The only one left alone on purpose: the end that becomes right.
    assert all("song's end" in why for _, why in plan.skipped), plan.skipped
    for edit in plan.edits:
        edit.save(backup=folder.parent / "backup")
    return codes(folder)


SAFE_CHART_CODES = {
    "bad-sustain-gap",
    "baby-sustain",
    "duplicate-note",
    "orphan-modifier",
    "empty-star-power",
    "empty-solo-section",
    "bad-end-event",
    "bad-line",
    "extra-value",
}


def test_the_chart_has_the_mistakes(tmp_path: Path) -> None:
    found = set(codes(song_folder(tmp_path)))
    assert SAFE_CHART_CODES | {"unknown-note", "invalid-value", "bad-ini-line"} <= found


def test_safe_fixes_remove_their_mistakes_and_nothing_else(tmp_path: Path) -> None:
    folder = song_folder(tmp_path)
    before = codes(folder)
    left = fix(folder, SAFE_CHART_CODES)
    assert not set(left) & SAFE_CHART_CODES
    # The other mistakes are all still there.
    assert [code for code in before if code not in SAFE_CHART_CODES] == left
    chart = (folder / "notes.chart").read_text()
    assert "  0 = N 0 84\n" in chart  # Ends 40 ms (15.4 ticks) before the next note, at 100.
    assert "  384 = N 2 0\n" in chart  # Too short to hold.
    assert chart.count("576 = N 3") == 1 and "  576 = N 3 40\n" in chart
    for gone in ("768 = N 5 0", "1000 = S 2 50", "E solo", "junk = line", '100 = E "end"'):
        assert gone not in chart
    assert '2000 = E "end"' in chart and "1300 = N 9 0" in chart
    ini = (folder / "song.ini").read_text()
    assert "diff_bass" not in ini and "diff_guitar = 4.5" in ini
    # The originals were backed up.
    assert sorted(p.name for p in (tmp_path / "backup").rglob("*") if p.is_file()) == [
        "notes.chart",
        "song.ini",
    ]


def test_choices(tmp_path: Path) -> None:
    folder = song_folder(tmp_path)
    choices = {"unknown-note": "remove", "invalid-value": "pro_drums", "bad-ini-line": "remove"}
    left = fix(folder, set(choices), choices)
    assert not set(left) & set(choices)
    assert "1300 = N 9" not in (folder / "notes.chart").read_text()
    ini = (folder / "song.ini").read_text()
    assert "diff_guitar = 4\n" in ini or "diff_guitar = 4\r\n" in ini
    assert "not a value" not in ini


def test_ignored_and_unknown_kinds_are_skipped(tmp_path: Path) -> None:
    folder = song_folder(tmp_path)
    problems = [
        p for p in validate_folder(folder) if p.code in ("unknown-note", "is-default-b-p-m")
    ]
    plan = plan_fixes(folder, problems)
    assert not plan.edits and not plan.fixed
    reasons = {problem.code: why for problem, why in plan.skipped}
    assert "Ignored" in reasons["unknown-note"] and "person" in reasons["is-default-b-p-m"]
    assert can_fix("empty-star-power") and not can_fix("unknown-note")
    assert can_fix("unknown-note", {"unknown-note": "remove"})
    assert all(next(iter(options)) == IGNORE for options in CHOICES.values())
    assert not set(SAFE) & set(CHOICES)


def test_safe_fixes_can_be_ignored(tmp_path: Path) -> None:
    folder = song_folder(tmp_path)
    problems = [p for p in validate_folder(folder) if p.code == "empty-star-power"]
    assert problems
    plan = plan_fixes(folder, problems, {"empty-star-power": IGNORE})
    assert not plan.edits and not plan.fixed
    assert all("Ignored" in why for _, why in plan.skipped)
    assert not can_fix("empty-star-power", {"empty-star-power": IGNORE})
    # Said outright, the fix is the same as the default.
    assert can_fix("empty-star-power", {"empty-star-power": FIX})
    assert plan_fixes(folder, problems, {"empty-star-power": FIX}).fixed


def test_every_fixable_kind_has_options() -> None:
    for code in SAFE:
        assert list(options(code)) == [FIX, IGNORE] and default_choice(code) == FIX
    for code in CHOICES:
        assert options(code) == CHOICES[code] and default_choice(code) == IGNORE
    assert options("no-audio") == {} and not can_fix("no-audio")


def test_broken_notes_can_be_merged_or_removed(tmp_path: Path) -> None:
    chart = CHART.replace("  1200 = N 0 0\n", "  1200 = N 0 0\n  1203 = N 2 0\n")
    for choice, expected in (("merge", "1200 = N 2 0"), ("remove", None)):
        (tmp_path / choice).mkdir()
        folder = song_folder(tmp_path / choice, chart)
        left = fix(folder, {"broken-note"}, {"broken-note": choice})
        assert "broken-note" not in left
        text_now = (folder / "notes.chart").read_text()
        assert "1203 = N 2" not in text_now
        assert (expected in text_now) if expected else True


def test_unmatched_solo_can_be_closed(tmp_path: Path) -> None:
    chart = CHART.replace("  1500 = E soloend\n", "")
    folder = song_folder(tmp_path, chart)
    assert "unmatched-solo" in codes(folder)
    left = fix(folder, {"unmatched-solo"}, {"unmatched-solo": "close"})
    assert "unmatched-solo" not in left
    assert "1700 = E soloend" in (folder / "notes.chart").read_text()


# --- MIDI


def midi_chart(tmp_path: Path) -> Path:
    guitar = body(
        "PART GUITAR",
        *note(0, 96, 240),
        *note(960, 116, 100),  # Star power with no notes on any difficulty.
        *note(1920, 97, 10),
        (2000, bytes([0x90, 98, 100])),  # Never ends.
    )
    events = body("EVENTS", text(480, "[end]"), text(4000, "[end]"))
    folder = tmp_path / "midi"
    folder.mkdir()
    (folder / "notes.mid").write_bytes(header() + chunk(body(None)) + chunk(guitar) + chunk(events))
    (folder / "song.ini").write_text("[song]\nname = x\nartist = y\ncharter = z\ndiff_guitar = 2\n")
    (folder / "song.ogg").write_bytes(b"")
    return folder


def test_midi_fixes(tmp_path: Path) -> None:
    folder = midi_chart(tmp_path)
    wanted = {"empty-star-power", "bad-end-event", "unfinished-note"}
    assert wanted <= set(codes(folder))
    left = fix(folder, wanted)
    assert not set(left) & wanted
    song = load(folder)
    assert [event.tick for event in song.events if event.text == "end"] == [4000]


def test_shared_midi_phrases_are_kept_if_another_difficulty_uses_them(tmp_path: Path) -> None:
    folder = midi_chart(tmp_path)
    data = (folder / "notes.mid").read_bytes()
    # A Hard note inside the star power: it is not empty for Hard.
    guitar = body("PART GUITAR", *note(0, 96, 240), *note(960, 116, 100), *note(980, 84, 10))
    (folder / "notes.mid").write_bytes(data[:14] + chunk(body(None)) + chunk(guitar))
    problems = [p for p in validate_folder(folder) if p.code == "empty-star-power"]
    plan = plan_fixes(folder, problems)
    assert not plan.edits and "shared" in plan.skipped[0][1]


# --- Files


def test_files_are_renamed_and_extra_ones_removed(tmp_path: Path) -> None:
    folder = song_folder(tmp_path)
    (folder / "song.ini").rename(folder / "Song Info.ini")
    (folder / "extra.mid").write_bytes(header() + chunk(body("PART GUITAR", *note(0, 96))))
    left = fix(
        folder,
        {"invalid-ini", "multiple-chart", "invalid-chart"},
        {"multiple-chart": "loaded"},
    )
    names = sorted(p.name for p in folder.iterdir())
    assert "song.ini" in names and "Song Info.ini" not in names
    assert "extra.mid" not in names and "notes.chart" in names
    assert not {"invalid-ini", "multiple-chart", "invalid-chart"} & set(left)
    backups = {p.name for p in (tmp_path / "backup").rglob("*") if p.is_file()}
    assert {"Song Info.ini", "extra.mid"} <= backups


def test_windows_desktop_ini_is_never_a_song_ini(tmp_path: Path) -> None:
    folder = song_folder(tmp_path)
    (folder / "desktop.ini").write_text("[.ShellClassInfo]\nIconResource=x\n")
    found = codes(folder)
    assert "invalid-ini" not in found and "multiple-ini-files" not in found
    (folder / "song.ini").unlink()
    assert "no-metadata" in codes(folder)
    left = fix(folder, {"no-metadata"})
    assert "no-metadata" not in left and (folder / "desktop.ini").exists()


def test_a_missing_song_ini_is_made_and_images_resized(tmp_path: Path) -> None:
    folder = song_folder(tmp_path)
    (folder / "song.ini").unlink()
    Image.new("RGB", (600, 600)).save(folder / "album.png")
    left = fix(folder, {"no-metadata", "album-art-size"})
    assert "no-metadata" not in left and "album-art-size" not in left
    with Image.open(folder / "album.png") as image:
        assert image.size == (512, 512)


@pytest.mark.parametrize("code", sorted(SAFE))
def test_every_safe_fix_explains_itself(code: str) -> None:
    assert SAFE[code] and SAFE[code][0].isupper()


def test_a_problem_without_a_place_is_skipped(tmp_path: Path) -> None:
    folder = song_folder(tmp_path)
    plan = plan_fixes(folder, [Diagnostic(Severity.WARNING, "empty-star-power", "x")])
    assert plan.skipped and "where" in plan.skipped[0][1]


def test_audio_is_renamed_to_its_stem(tmp_path: Path) -> None:
    # Only the case is wrong: the file is renamed in place, even where case is ignored.
    folder = song_folder(tmp_path)
    (folder / "song.ogg").rename(folder / "Song.OGG")
    (folder / "Guitar.ogg").write_bytes(b"guitar")
    assert codes(folder).count("invalid-audio") == 2
    left = fix(folder, {"invalid-audio"})
    assert "invalid-audio" not in left
    names = sorted(path.name for path in folder.iterdir())
    assert "song.ogg" in names and "guitar.ogg" in names
    assert "Song.OGG" not in names and "Guitar.ogg" not in names
    assert (folder / "guitar.ogg").read_bytes() == b"guitar"


def test_audio_with_any_name_becomes_song_only_when_it_is_the_only_audio(
    tmp_path: Path,
) -> None:
    folder = song_folder(tmp_path)
    (folder / "song.ogg").rename(folder / "track 1.mp3")
    (folder / "preview.ogg").write_bytes(b"")  # Not part of the song.
    fix(folder, {"invalid-audio"})
    assert (folder / "song.mp3").exists() and not (folder / "track 1.mp3").exists()

    # With other audio, which part it is cannot be told.
    (tmp_path / "other").mkdir()
    other = song_folder(tmp_path / "other")
    (other / "mystery.ogg").write_bytes(b"")
    problems = [p for p in validate_folder(other) if p.code == "invalid-audio"]
    plan = plan_fixes(other, problems)
    assert not plan.edits and "cannot be told" in plan.skipped[0][1]


def test_other_song_ini_values_join_the_same_edit(tmp_path: Path) -> None:
    folder = song_folder(tmp_path)
    problems = [p for p in validate_folder(folder) if p.code == "extra-value"]
    plan = plan_fixes(folder, problems, ini={"song_length": "185250"})
    ini_edits = [edit for edit in plan.edits if edit.path.name == "song.ini"]
    assert len(ini_edits) == 1  # The fix and the extra value: one edit.
    for edit in plan.edits:
        edit.save()
    text = (folder / "song.ini").read_text()
    assert "song_length = 185250" in text and "diff_bass" not in text
