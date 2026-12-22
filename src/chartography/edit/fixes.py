"""Fixing simple mistakes that ``validate_folder`` finds.

Some mistakes have one obvious fix, which ``SAFE`` lists. They are fixed unless
``plan_fixes`` is told to ``IGNORE`` them. Others can be fixed in more than one
way, so ``CHOICES`` lists the ways, and ``plan_fixes`` is told which to use for
each; they are ignored unless it is. ``options`` gives the choices for any kind.

Like the rest of ``chartography.edit``, nothing is written until the planned
changes are saved. Fixes to the notes of a chart change the song as games know
it, so only fix charts that are not released yet.

Example:
    >>> from chartography.analysis.files import validate_folder
    >>> folder = "My pack/Example"
    >>> plan = plan_fixes(folder, validate_folder(folder))  # doctest: +SKIP
    >>> for problem, what in plan.fixed:  # doctest: +SKIP
    ...     print(problem.code, what)
    empty-star-power Remove the star power phrase, which has no notes
    >>> for edit in plan.edits:  # doctest: +SKIP
    ...     edit.save(backup="Backup")
"""

from __future__ import annotations

import os
import re
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from os import PathLike
from pathlib import Path
from typing import Any, Final

from chartography.analysis.files import (
    _ALBUM_NAMES,
    _AUDIO_NAMES,
    _AUDIO_TYPES,
    _VIDEO_TYPES,
    ini_files,
)
from chartography.analysis.validation import SUSTAIN_GAP
from chartography.edit.chart import ChartEvent, edit_chart
from chartography.edit.files import FileEdit
from chartography.edit.images import resize_image
from chartography.edit.ini import edit_ini
from chartography.edit.midi import MidiEvent, MidiNote, MidiText, edit_midi
from chartography.errors import ChartError, Diagnostic
from chartography.io import _chart_codes as chart_codes
from chartography.io import _midi_codes as midi_codes
from chartography.io import choose_chart, load
from chartography.model import Difficulty, Instrument, Song, TrackKey

IGNORE: Final = "ignore"
"""The choice that makes no changes."""

FIX: Final = "fix"
"""The choice that fixes one of ``SAFE`` in its one way. It is the default for them."""

SAFE: Final[Mapping[str, str]] = {
    "empty-star-power": "Remove the star power phrase, which has no notes",
    "empty-solo-section": "Remove the solo, which has no notes",
    "empty-flex-lane": "Remove the roll, tremolo or trill lane, which has no notes",
    "overlapping-phrases": "End the phrase before where the next one starts",
    "bad-end-event": "Remove the end event",
    "duplicate-note": "Keep one copy of the note, with the longest sustain",
    "orphan-modifier": "Remove the modifier, which has no note to change",
    "unfinished-note": "Remove the note, which never ends",
    "bad-line": "Remove the lines that cannot be read",
    "bad-sustain-gap": "Shorten sustains to end 40 ms before the next note",
    "overlapping-sustain": "Shorten the sustain to end 40 ms before the lane is played again",
    "baby-sustain": "Remove the sustain, which is too short to hold",
    "extra-value": "Remove the rating, as that instrument is not charted",
    "invalid-chart": "Rename the chart to notes.chart or notes.mid",
    "invalid-ini": "Rename the file to song.ini",
    "invalid-audio": (
        "Rename the audio to the part it is: its name in lowercase, or song if it is the "
        "song's only audio"
    ),
    "invalid-metadata": "Add a [song] line at the top of song.ini",
    "no-metadata": "Make a song.ini from the chart",
    "album-art-size": "Resize the album art to 512x512",
    "background-size": "Resize the background to 720p, 1080p or 1440p",
}
"""Mistakes with one obvious fix, and what it does."""

_KEEP_FILES: Final = {
    IGNORE: "Make no changes",
    "largest": "Keep the largest file, and remove the others",
    "newest": "Keep the most recently changed file, and remove the others",
}

CHOICES: Final[Mapping[str, Mapping[str, str]]] = {
    "uneven-star-power": {
        IGNORE: "Make no changes",
        "copy": "Copy the hardest difficulty's star power (.chart only)",
    },
    "bad-star-power": {
        IGNORE: "Make no changes",
        "match": "Set multiplier_note to the star power the chart uses",
        "remove": "Remove multiplier_note from song.ini",
    },
    "invalid-value": {
        IGNORE: "Make no changes",
        "pro_drums": (
            "Round decimals and remove a bad multiplier_note. If both drum kits are on, keep "
            "pro_drums"
        ),
        "five_lane_drums": (
            "Round decimals and remove a bad multiplier_note. If both drum kits are on, keep "
            "five_lane_drums"
        ),
    },
    "unmatched-solo": {
        IGNORE: "Make no changes",
        "remove": "Remove the solo start or end that has no partner",
        "close": "End a solo that never ends at the track's last note; remove a stray end",
    },
    "unknown-event": {IGNORE: "Make no changes", "remove": "Remove the event"},
    "unknown-note": {IGNORE: "Make no changes", "remove": "Remove the note"},
    "unknown-phrase": {IGNORE: "Make no changes", "remove": "Remove the phrase"},
    "five-lane-note": {
        IGNORE: "Make no changes",
        "five_lane": "Set five_lane_drums = True in song.ini",
    },
    "broken-note": {
        IGNORE: "Make no changes",
        "remove": "Remove the later note",
        "merge": "Move the later note onto the earlier one, making a chord",
    },
    "bad-ini-line": {
        IGNORE: "Make no changes",
        "remove": "Remove the line",
        "join": "Add the line to the end of the line before it",
    },
    "multiple-chart": {
        IGNORE: "Make no changes",
        "loaded": "Keep the chart games load, and remove the others",
    },
    "multiple-ini-files": {
        IGNORE: "Make no changes",
        "loaded": "Keep song.ini, and remove the others",
    },
    "multiple-album-art": dict(_KEEP_FILES),
    "multiple-audio": dict(_KEEP_FILES),
    "multiple-video": dict(_KEEP_FILES),
}
"""Mistakes that can be fixed in more than one way, and the ways. Each starts with
``IGNORE``."""


def options(code: str) -> Mapping[str, str]:
    """The ways a kind of mistake can be handled, each with what it does.

    Args:
        code: The mistake's code, as in ``Diagnostic.code``.

    Returns:
        For one of ``SAFE``, ``FIX`` then ``IGNORE``. For one of ``CHOICES``, its
        ways, starting with ``IGNORE``. Nothing for a kind that cannot be fixed.
        The first is the default.

    Example:
        >>> list(options("empty-star-power"))
        ['fix', 'ignore']
        >>> list(options("broken-note"))
        ['ignore', 'remove', 'merge']
        >>> options("no-audio")
        {}
    """
    if code in SAFE:
        return {FIX: SAFE[code], IGNORE: "Make no changes"}
    return CHOICES.get(code, {})


def default_choice(code: str) -> str:
    """The choice used for a kind of mistake when none is given.

    Example:
        >>> default_choice("empty-star-power"), default_choice("broken-note")
        ('fix', 'ignore')
    """
    return next(iter(options(code)), IGNORE)


def can_fix(code: str, choices: Mapping[str, str] | None = None) -> bool:
    """Whether a kind of mistake would be fixed.

    Args:
        code: The mistake's code, as in ``Diagnostic.code``.
        choices: The way to fix each kind, by code. Leaving one of ``SAFE`` out
            fixes it; leaving one of ``CHOICES`` out ignores it.

    Returns:
        Whether the kind can be fixed and its choice is not ``IGNORE``.

    Example:
        >>> can_fix("empty-star-power"), can_fix("broken-note")
        (True, False)
        >>> can_fix("broken-note", {"broken-note": "remove"})
        True
        >>> can_fix("empty-star-power", {"empty-star-power": "ignore"})
        False
    """
    if code not in SAFE and code not in CHOICES:
        return False
    return (choices or {}).get(code, default_choice(code)) != IGNORE


@dataclass(frozen=True, slots=True)
class FixPlan:
    """What ``plan_fixes`` would change.

    Attributes:
        edits: The changes to save. Several fixes to one file are one edit.
        fixed: Each mistake that would be fixed, with what is done.
        skipped: Each mistake that would not be, with why.

    Example:
        >>> FixPlan().edits
        ()
    """

    edits: tuple[FileEdit, ...] = ()
    fixed: tuple[tuple[Diagnostic, str], ...] = ()
    skipped: tuple[tuple[Diagnostic, str], ...] = ()


def plan_fixes(
    folder: str | PathLike[str],
    problems: Iterable[Diagnostic],
    choices: Mapping[str, str] | None = None,
    *,
    ini: Mapping[str, str] | None = None,
) -> FixPlan:
    """Plan fixes for mistakes that ``validate_folder`` found in a song folder.

    Only the mistakes given are fixed, so fixes can be chosen one at a time.
    Everything else in the files stays exactly as it is.

    Args:
        folder: Song folder.
        problems: Mistakes to fix, from ``validate_folder`` on this folder.
        choices: The way to fix each kind, by code, from ``options``. Kinds of
            ``SAFE`` left out are fixed; kinds of ``CHOICES`` left out are ignored.
        ini: Other ``song.ini`` values to set at the same time, for fixes the
            caller works out itself. All changes to ``song.ini`` are one edit.

    Returns:
        The plan. Mistakes that cannot be fixed, or are ignored, are in
        ``skipped`` with the reason.

    Raises:
        NotADirectoryError: If ``folder`` is not a folder.

    Example:
        >>> choices = {"broken-note": "merge"}
        >>> plan = plan_fixes("My pack/Example", problems, choices)  # doctest: +SKIP
    """
    folder = Path(folder)
    if not folder.is_dir():
        raise NotADirectoryError(f"not a folder: {folder}")
    planner = _Planner(folder, dict(choices or {}))
    for problem in problems:
        planner.add(problem)
    planner.ini.update(ini or {})
    return planner.finish()


# --- Planning


class _Skip(Exception):
    """A mistake that will not be fixed, and why."""


_Handler = Callable[["_Planner", Diagnostic, str], str]
_HANDLERS: dict[str, _Handler] = {}
_QUOTED: Final = re.compile(r'"([^"]+)"')
_NUMBER: Final = re.compile(r"[-+]?\d+(\.\d+)?")


def _handles(*codes: str) -> Callable[[_Handler], _Handler]:
    def register(function: _Handler) -> _Handler:
        for code in codes:
            _HANDLERS[code] = function
        return function

    return register


@dataclass(slots=True)
class _Planner:
    folder: Path
    choices: dict[str, str]
    names: list[str] = field(default_factory=list)
    fixed: list[tuple[Diagnostic, str]] = field(default_factory=list)
    skipped: list[tuple[Diagnostic, str]] = field(default_factory=list)
    # The chart, and what to change in it, by the place of each event.
    chart: Path | None = None
    events: list[ChartEvent | MidiEvent] | None = None
    changed: dict[int, list[ChartEvent | MidiEvent]] = field(default_factory=dict)
    groups: dict[str, list[tuple[int, int]]] = field(default_factory=dict)  # Tick and place.
    added: list[ChartEvent | MidiEvent] = field(default_factory=list)
    drop_bad_lines: bool = False
    song: Song | None = None
    # song.ini.
    ini: dict[str, str | int | float | None] = field(default_factory=dict)
    ini_create: bool = False
    ini_header: bool = False
    ini_remove: set[str] = field(default_factory=set)
    ini_join: set[str] = field(default_factory=set)
    # Other files.
    # By exact file name: Windows paths ignore case, so Song.ogg and song.ogg would clash.
    files: dict[str, FileEdit] = field(default_factory=dict)
    renames: dict[str, str] = field(default_factory=dict)  # Old name to new.

    def __post_init__(self) -> None:
        self.names = sorted(entry.name for entry in os.scandir(self.folder) if entry.is_file())
        chosen = choose_chart(self.names)
        self.chart = self.folder / chosen if chosen else None

    # --- Each mistake

    def add(self, problem: Diagnostic) -> None:
        handler = _HANDLERS.get(problem.code)
        if handler is None:
            self.skipped.append((problem, "This kind of mistake needs a person to fix it"))
            return
        choice = self.choices.get(problem.code, default_choice(problem.code))
        if choice == IGNORE:
            self.skipped.append((problem, "Ignored, as chosen in the settings"))
            return
        try:
            self.fixed.append((problem, handler(self, problem, choice)))
        except _Skip as reason:
            self.skipped.append((problem, str(reason)))
        except (ChartError, OSError, ValueError) as error:
            self.skipped.append((problem, f"Cannot be fixed: {error}"))

    def finish(self) -> FixPlan:
        edits: list[FileEdit] = []
        if self.changed or self.added or self.drop_bad_lines:
            edits.append(self._chart_edit())
        if self.ini or self.ini_create or self.ini_header or self.ini_remove or self.ini_join:
            edits.append(
                edit_ini(
                    self.folder,
                    self.ini,
                    create=self.ini_create,
                    add_header=self.ini_header,
                    remove_lines=self.ini_remove,
                    join_lines=self.ini_join,
                )
            )
        edits += self.files.values()
        return FixPlan(
            tuple(edit for edit in edits if edit.changed), tuple(self.fixed), tuple(self.skipped)
        )

    # --- The chart

    @property
    def midi(self) -> bool:
        return self.chart is not None and self.chart.suffix.lower() == ".mid"

    def loaded(self) -> Song:
        if self.chart is None:
            raise _Skip("There is no chart")
        if self.song is None:
            self.song = load(self.chart)
        return self.song

    def all_events(self) -> list[ChartEvent | MidiEvent]:
        """Every event in the chart, in the order the editors pass them on."""
        if self.chart is None:
            raise _Skip("There is no chart")
        if self.events is None:
            found: list[ChartEvent | MidiEvent] = []

            def collect(event: ChartEvent | MidiEvent) -> ChartEvent | MidiEvent:
                found.append(event)
                return event

            # The editors each pass their own kind of event, which collect takes both of.
            passing: Any = collect
            if self.midi:
                edit_midi(self.chart, passing)
            else:
                edit_chart(self.chart, passing)
            self.events = found
            # Each section or track's events in tick order, so searches can skip the rest.
            for index, event in enumerate(found):
                self.groups.setdefault(_group(event), []).append((event.tick, index))
            for places in self.groups.values():
                places.sort()
        return self.events

    def current(self, index: int) -> list[ChartEvent | MidiEvent]:
        """What an event will become, given the changes planned so far."""
        events = self.all_events()
        return self.changed.get(index, [events[index]])

    def set(self, index: int, new: Sequence[ChartEvent | MidiEvent]) -> None:
        self.changed[index] = list(new)

    def find(
        self,
        test: Callable[[ChartEvent | MidiEvent], bool],
        group: str | None = None,
        ticks: tuple[int, int] | None = None,
    ) -> list[tuple[int, ChartEvent | MidiEvent]]:
        """Events that pass a test, as they will be after the changes planned so far.

        Args:
            test: What to look for.
            group: Only look in this ``.chart`` section or MIDI track.
            ticks: Only look at events that were from this tick to this one,
                both included. Needs ``group``.
        """
        events = self.all_events()
        if group is None:
            places: Iterable[int] = range(len(events))
        else:
            ordered = self.groups.get(group, [])
            start, end = 0, len(ordered)
            if ticks is not None:
                start = bisect_left(ordered, (ticks[0], -1))
                end = bisect_right(ordered, (ticks[1], len(events)))
            places = [index for _, index in ordered[start:end]]
        found = []
        for index in places:
            for event in self.current(index):
                if test(event):
                    found.append((index, event))
        return found

    def _chart_edit(self) -> FileEdit:
        assert self.chart is not None
        events = self.all_events()
        position = 0

        def change(
            event: ChartEvent | MidiEvent,
        ) -> ChartEvent | MidiEvent | list[ChartEvent | MidiEvent]:
            nonlocal position
            index, position = position, position + 1
            if events[index] != event:
                raise ChartError("the chart changed while fixes were planned")
            new = self.changed.get(index)
            # The event itself, not a list holding it, tells the editors nothing changed.
            return event if new is None or new == [event] else new

        passing: Any = change  # Each editor passes only its own kind of event.
        if self.midi:
            midi_added = [event for event in self.added if not isinstance(event, ChartEvent)]
            return edit_midi(self.chart, passing, add=midi_added)
        chart_added = [event for event in self.added if isinstance(event, ChartEvent)]
        return edit_chart(self.chart, passing, add=chart_added, drop_bad_lines=self.drop_bad_lines)

    # --- Tracks

    def section(self, problem: Diagnostic) -> str:
        """The ``.chart`` section a mistake is in."""
        if self.midi:
            raise _Skip("Only .chart files have this")
        source = problem.source or ""
        if source in chart_codes.TRACK_SECTIONS or source in ("Events", "SyncTrack"):
            return source
        key = _track_key(source)
        names = {e.section for e in self.all_events() if isinstance(e, ChartEvent)}
        for name in names:
            if chart_codes.TRACK_SECTIONS.get(name) == key:
                return name
        raise _Skip(f"There is no track for {source or 'this mistake'}")

    def key(self, problem: Diagnostic) -> TrackKey:
        key = _track_key(problem.source or "")
        if key is None:
            raise _Skip("It does not say which track it is in")
        return key

    def midi_track(self, problem: Diagnostic) -> str:
        """The MIDI track a mistake is in."""
        source = problem.source or ""
        tracks = {e.track for e in self.all_events() if not isinstance(e, ChartEvent)}
        if source in tracks:
            return source
        key = self.key(problem)
        for name in sorted(tracks):
            if midi_codes.INSTRUMENT_TRACKS.get(name) == key.instrument:
                return name
        raise _Skip(f"There is no track for {source}")

    def seconds(self, tick: int) -> float:
        return self.loaded().tempo_map.tick_to_seconds(tick)

    def tick_at(self, seconds: float) -> int:
        return int(self.loaded().tempo_map.seconds_to_tick(seconds))

    # --- Other files

    def remove_file(self, name: str, why: str) -> None:
        path = self.folder / name
        # A file that goes away is not renamed as well.
        renamed_to = self.renames.pop(name, None)
        if renamed_to is not None:
            self.files.pop(renamed_to, None)
        self.files[name] = FileEdit(path, path.read_bytes(), None, (f"removed: {why}",))

    def rename_file(self, name: str, new: str) -> None:
        if name == new:
            return
        # Only the case differs: the file itself is the one with that name.
        case_only = name.lower() == new.lower()
        if any(other.lower() == new.lower() and other != name for other in self.names):
            raise _Skip(f"{new} already exists")
        old, path = self.folder / name, self.folder / new
        if name in self.files and name not in self.renames:
            raise _Skip(f"{name} is being removed")
        data = old.read_bytes()
        made = FileEdit(path, None, data, (f"made from {name}",))
        gone = FileEdit(old, data, None, (f"renamed to {new}",))
        if case_only:
            # Where case is ignored, the old file must go first, or the new one is
            # taken to be there already. Saving keeps this order.
            self.files[name], self.files[new] = gone, made
        else:
            self.files[new], self.files[name] = made, gone
        self.renames[name] = new


def _track_key(source: str) -> TrackKey | None:
    """The track a mistake is in, from a source such as ``EXPERT GUITAR``."""
    if source in chart_codes.TRACK_SECTIONS:
        return chart_codes.TRACK_SECTIONS[source]
    difficulty, _, instrument = source.partition(" ")
    if difficulty in Difficulty.__members__ and instrument in Instrument.__members__:
        return TrackKey(Instrument[instrument], Difficulty[difficulty])
    return None


def _tick(problem: Diagnostic) -> int:
    if problem.tick is None:
        raise _Skip("It does not say where it is")
    return problem.tick


def _group(event: ChartEvent | MidiEvent) -> str:
    """The ``.chart`` section or MIDI track an event is in."""
    return event.section if isinstance(event, ChartEvent) else event.track


def _code(event: ChartEvent | MidiEvent) -> int:
    """A ``.chart`` note's code, or a MIDI note's pitch, or -1."""
    if isinstance(event, MidiNote):
        return event.pitch
    if isinstance(event, ChartEvent):
        return (_numbers(event.value) or [-1])[0]
    return -1


def _numbers(value: str) -> list[int] | None:
    try:
        return [int(part) for part in value.split()]
    except ValueError:
        return None


# --- Phrases


def _is_phrase(event: ChartEvent, codes: Iterable[int], tick: int | None = None) -> bool:
    numbers = _numbers(event.value)
    return (
        event.kind == "S"
        and numbers is not None
        and len(numbers) == 2
        and numbers[0] in codes
        and (tick is None or event.tick == tick)
    )


def _midi_phrase_pitches(planner: _Planner) -> tuple[int, int | None]:
    """The pitches of star power and solos, which some old charts swap."""
    if planner.loaded().metadata.multiplier_note == midi_codes.SOLO_PITCH:
        return midi_codes.SOLO_PITCH, None
    return midi_codes.STAR_POWER_PITCH, midi_codes.SOLO_PITCH


def _shared_has_notes(planner: _Planner, instrument: Instrument, start: int, end: int) -> bool:
    """Whether any difficulty of an instrument has notes in a span. MIDI phrases are shared."""
    song = planner.loaded()
    return any(
        track.between(start, end)
        for key, track in song.tracks.items()
        if key.instrument is instrument
    )


def _remove_midi_phrase(planner: _Planner, problem: Diagnostic, pitches: Iterable[int]) -> None:
    track, tick, wanted = planner.midi_track(problem), _tick(problem), set(pitches)
    found = planner.find(
        lambda e: (
            isinstance(e, MidiNote) and e.track == track and e.tick == tick and e.pitch in wanted
        ),
        group=track,
        ticks=(tick, tick),
    )
    if not found:
        raise _Skip("The phrase was not found")
    index, note = found[0]
    assert isinstance(note, MidiNote)
    if _shared_has_notes(
        planner, planner.key(problem).instrument, note.tick, note.tick + note.length
    ):
        raise _Skip(
            "In a .mid file the phrase is shared by every difficulty, and another has notes"
        )
    planner.set(index, [])


@_handles("empty-star-power")
def _empty_star_power(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    if planner.midi:
        _remove_midi_phrase(planner, problem, [_midi_phrase_pitches(planner)[0]])
    else:
        section, tick = planner.section(problem), _tick(problem)
        found = planner.find(
            lambda e: (
                isinstance(e, ChartEvent) and e.section == section and _is_phrase(e, [2], tick)
            ),
            group=section,
            ticks=(tick, tick),
        )
        if not found:
            raise _Skip("The phrase was not found")
        planner.set(found[0][0], [])
    return SAFE["empty-star-power"]


@_handles("empty-flex-lane")
def _empty_flex_lane(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    if planner.midi:
        pitches = {*midi_codes.FRET_LANE_PITCHES, *midi_codes.DRUM_LANE_PITCHES}
        _remove_midi_phrase(planner, problem, pitches)
    else:
        section, tick = planner.section(problem), _tick(problem)
        found = planner.find(
            lambda e: (
                isinstance(e, ChartEvent) and e.section == section and _is_phrase(e, [65, 66], tick)
            ),
            group=section,
            ticks=(tick, tick),
        )
        if not found:
            raise _Skip("The lane was not found")
        planner.set(found[0][0], [])
    return SAFE["empty-flex-lane"]


@_handles("empty-solo-section")
def _empty_solo(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    if planner.midi:
        solo = _midi_phrase_pitches(planner)[1]
        if solo is None:
            raise _Skip("This chart uses the solo pitch for star power")
        _remove_midi_phrase(planner, problem, [solo])
        return SAFE["empty-solo-section"]
    section, tick = planner.section(problem), _tick(problem)
    texts = [
        (index, event)
        for index, event in planner.find(
            lambda e: isinstance(e, ChartEvent) and e.section == section and e.kind == "E",
            group=section,
        )
        if isinstance(event, ChartEvent)
    ]
    start = next((i for i, e in texts if e.tick == tick and e.text == chart_codes.SOLO_START), None)
    end = next((i for i, e in texts if e.tick >= tick and e.text == chart_codes.SOLO_END), None)
    if start is None or end is None:
        raise _Skip("The solo was not found")
    planner.set(start, [])
    planner.set(end, [])
    return SAFE["empty-solo-section"]


@_handles("overlapping-phrases")
def _overlapping_phrases(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    section, tick = planner.section(problem), _tick(problem)
    phrases = planner.find(
        lambda e: isinstance(e, ChartEvent) and e.section == section and _is_phrase(e, [2]),
        group=section,
    )
    for index, event in phrases:
        assert isinstance(event, ChartEvent)
        code, length = _numbers(event.value) or [0, 0]
        if event.tick < tick < event.tick + length:
            planner.set(index, [replace(event, value=f"{code} {tick - event.tick}")])
            return SAFE["overlapping-phrases"]
    raise _Skip("Only overlapping star power can be fixed")


@_handles("uneven-star-power")
def _uneven_star_power(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    section = planner.section(problem)
    key = planner.key(problem)
    song = planner.loaded()
    harder = [k for k in song.tracks if k.instrument is key.instrument and song.tracks[k].notes]
    hardest = max(harder, key=lambda k: k.difficulty)
    model = next(n for n, k in chart_codes.TRACK_SECTIONS.items() if k == hardest)
    copies = [
        replace(event, section=section)
        for _, event in planner.find(
            lambda e: isinstance(e, ChartEvent) and e.section == model and _is_phrase(e, [2]),
            group=model,
        )
        if isinstance(event, ChartEvent)
    ]
    for index, _ in planner.find(
        lambda e: isinstance(e, ChartEvent) and e.section == section and _is_phrase(e, [2]),
        group=section,
    ):
        planner.set(index, [])
    planner.added += copies
    return f"Copy the star power of {model}"


@_handles("unmatched-solo")
def _unmatched_solo(planner: _Planner, problem: Diagnostic, choice: str) -> str:
    section, tick = planner.section(problem), _tick(problem)
    texts = planner.find(
        lambda e: isinstance(e, ChartEvent) and e.section == section and e.tick == tick,
        group=section,
        ticks=(tick, tick),
    )
    is_end = "no start" in problem.message
    text = chart_codes.SOLO_END if is_end else chart_codes.SOLO_START
    index = next((i for i, e in texts if isinstance(e, ChartEvent) and e.text == text), None)
    if index is None:
        raise _Skip("The solo marker was not found")
    if is_end or choice == "remove":
        planner.set(index, [])
        return "Remove the solo end, which has no start" if is_end else "Remove the solo start"
    notes = planner.find(
        lambda e: isinstance(e, ChartEvent) and e.section == section and e.kind == "N",
        group=section,
    )
    last = max((event.tick for _, event in notes), default=None)
    if last is None or last < tick:
        raise _Skip("There are no notes after the solo starts")
    planner.added.append(ChartEvent(section, last, "E", chart_codes.SOLO_END))
    return f"End the solo at the last note, at tick {last}"


# --- Events and notes


@_handles("bad-end-event")
def _bad_end(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    tick = _tick(problem)

    def is_end(event: ChartEvent | MidiEvent) -> bool:
        if isinstance(event, ChartEvent):
            return event.section == "Events" and event.text == "end"
        return isinstance(event, MidiText) and event.text.strip("[]") == "end"

    ends = planner.find(is_end)
    here = [index for index, event in ends if event.tick == tick]
    if not here:
        raise _Skip("The end event was not found")
    # A repeat after an end that is too early becomes the song's end once that
    # one is gone, so it is kept.
    # Judged on the chart as it is, so the order the mistakes are fixed in does not matter.
    song = planner.loaded()
    last = max((t.notes[-1].tick for t in song.tracks.values() if t.notes), default=0)
    original = [event.tick for event in planner.all_events() if is_end(event)]
    first = min(original)
    after_last = sorted(t for t in original if t >= last)
    if first < last and after_last and tick == after_last[0]:
        raise _Skip("Kept, as it is the song's end once the early one is removed")
    planner.set(here[0], [])
    return SAFE["bad-end-event"]


@_handles("duplicate-note")
def _duplicate_note(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    section, tick = planner.section(problem), _tick(problem)
    notes = planner.find(
        lambda e: (
            isinstance(e, ChartEvent) and e.section == section and e.tick == tick and e.kind == "N"
        ),
        group=section,
        ticks=(tick, tick),
    )
    by_code: dict[int, list[tuple[int, int]]] = {}
    for index, event in notes:
        assert isinstance(event, ChartEvent)
        numbers = _numbers(event.value)
        if numbers and len(numbers) == 2:
            by_code.setdefault(numbers[0], []).append((index, numbers[1]))
    repeated = {code: found for code, found in by_code.items() if len(found) > 1}
    if not repeated:
        raise _Skip("The repeated note was not found")
    for code, found in repeated.items():
        longest = max(length for _, length in found)
        first = found[0][0]
        planner.set(first, [ChartEvent(section, tick, "N", f"{code} {longest}")])
        for index, _ in found[1:]:
            planner.set(index, [])
    return SAFE["duplicate-note"]


@_handles("orphan-modifier")
def _orphan_modifier(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    section, tick = planner.section(problem), _tick(problem)
    key = chart_codes.TRACK_SECTIONS.get(section)
    notes = planner.find(
        lambda e: (
            isinstance(e, ChartEvent) and e.section == section and e.tick == tick and e.kind == "N"
        ),
        group=section,
        ticks=(tick, tick),
    )
    codes = {_code(event) for _, event in notes}
    drums = key is not None and key.instrument is Instrument.DRUMS
    six_fret = key is not None and key.instrument.value.startswith("ghl")
    lanes = set(chart_codes.GHL_NOTES if six_fret else chart_codes.FRET_NOTES)
    removed = False
    for index, event in notes:
        code = _code(event)
        if drums and code in chart_codes.DRUM_MODIFIERS:
            orphan = chart_codes.DRUM_MODIFIERS[code][0] not in codes
        elif not drums and code in chart_codes.FRET_MODIFIERS:
            orphan = not codes & lanes
        else:
            continue
        if orphan:
            planner.set(index, [])
            removed = True
    if not removed:
        raise _Skip("The modifier was not found")
    return SAFE["orphan-modifier"]


@_handles("unfinished-note")
def _unfinished_note(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    if not planner.midi:
        raise _Skip("Only .mid files have this")
    tick = _tick(problem)
    # The source is the track's number, not its name, so it is not used.
    found = planner.find(lambda e: isinstance(e, MidiNote) and e.length == 0 and e.tick == tick)
    if not found:
        raise _Skip("The note was not found")
    for index, _ in found:
        planner.set(index, [])
    return SAFE["unfinished-note"]


@_handles("bad-line")
def _bad_line(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    if planner.midi:
        raise _Skip("Only .chart files have this")
    planner.drop_bad_lines = True
    return SAFE["bad-line"]


def _remove_unknown(planner: _Planner, problem: Diagnostic, kinds: Iterable[str]) -> None:
    tick = _tick(problem)
    if planner.midi:
        raise _Skip("Tempo and time signatures cannot be changed in .mid files")
    section = planner.section(problem)
    code = _NUMBER.search(problem.message.rsplit(" ", 1)[-1])
    wanted = set(kinds)

    def unusable(event: ChartEvent | MidiEvent) -> bool:
        if not (isinstance(event, ChartEvent) and event.section == section and event.tick == tick):
            return False
        if event.kind not in wanted:
            return False
        numbers = _numbers(event.value)
        if "note type" in problem.message or "phrase type" in problem.message:
            return numbers is not None and code is not None and numbers[:1] == [int(code[0])]
        sizes = {"B": (1,), "TS": (1, 2)}.get(event.kind, (2,))
        return numbers is None or len(numbers) not in sizes or min(numbers) < 0

    found = planner.find(unusable)
    if not found:
        raise _Skip("It was not found")
    for index, _ in found:
        planner.set(index, [])


@_handles("unknown-event")
def _unknown_event(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    kind = problem.message.split()[1] if len(problem.message.split()) > 2 else ""
    _remove_unknown(planner, problem, [kind] if kind else ["N", "S", "B", "TS"])
    return "Remove the event, which cannot be used"


@_handles("unknown-note")
def _unknown_note(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    _remove_unknown(planner, problem, ["N"])
    return "Remove the note, which games do not know"


@_handles("unknown-phrase")
def _unknown_phrase(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    _remove_unknown(planner, problem, ["S"])
    return "Remove the phrase, which games do not know"


# --- Sustains


def _lane_codes(planner: _Planner, key: TrackKey) -> set[int]:
    """The ``.chart`` codes or MIDI pitches of a track's lanes."""
    six = key.instrument.value.startswith("ghl")
    if planner.midi:
        base = midi_codes.DIFFICULTY_BASES[key.difficulty]
        offsets = midi_codes.GHL_OFFSETS if six else midi_codes.FRET_OFFSETS
        return {base + offset for offset in offsets}
    return set(chart_codes.GHL_NOTES if six else chart_codes.FRET_NOTES)


def _sustains(
    planner: _Planner, problem: Diagnostic, test: Callable[[int, int, int], bool]
) -> list[tuple[int, ChartEvent | MidiEvent, int, int]]:
    """Sustained lanes in a track that pass a test, with each one's code and length."""
    lanes = _lane_codes(planner, planner.key(problem))
    found: list[tuple[int, ChartEvent | MidiEvent, int, int]] = []
    if planner.midi:
        track = planner.midi_track(problem)
        for index, event in planner.find(
            lambda e: isinstance(e, MidiNote) and e.track == track, group=track
        ):
            assert isinstance(event, MidiNote)
            if event.pitch in lanes and test(event.tick, event.pitch, event.length):
                found.append((index, event, event.pitch, event.length))
        return found
    section = planner.section(problem)
    for index, event in planner.find(
        lambda e: isinstance(e, ChartEvent) and e.section == section and e.kind == "N",
        group=section,
    ):
        assert isinstance(event, ChartEvent)
        numbers = _numbers(event.value)
        if numbers and len(numbers) == 2 and numbers[0] in lanes and numbers[1] > 0:
            if test(event.tick, numbers[0], numbers[1]):
                found.append((index, event, numbers[0], numbers[1]))
    return found


def _set_length(planner: _Planner, index: int, event: ChartEvent | MidiEvent, length: int) -> None:
    if isinstance(event, MidiNote):
        # A MIDI note always lasts a tick. Short ones are not held.
        planner.set(index, [replace(event, length=max(length, 1))])
    elif isinstance(event, ChartEvent):
        code = (_numbers(event.value) or [0])[0]
        planner.set(index, [replace(event, value=f"{code} {max(length, 0)}")])


def _end_before(planner: _Planner, start: int, before: int) -> int:
    """The longest length from ``start`` that ends ``SUSTAIN_GAP`` before a tick."""
    latest = planner.seconds(before) - SUSTAIN_GAP
    end = planner.tick_at(latest)
    # The nearest tick can be just too late, so step back to the last one in time.
    while end > start and planner.seconds(end) > latest + 1e-9:
        end -= 1
    return max(end - start, 0)


@_handles("bad-sustain-gap")
def _sustain_gap(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    tick = _tick(problem)
    now = planner.seconds(tick)
    found = _sustains(
        planner,
        problem,
        lambda start, code, length: (
            start < tick and now - SUSTAIN_GAP < planner.seconds(start + length) <= now + 1e-9
        ),
    )
    if not found:
        raise _Skip("The sustain was not found")
    for index, event, _, _ in found:
        _set_length(planner, index, event, _end_before(planner, event.tick, tick))
    return SAFE["bad-sustain-gap"]


@_handles("overlapping-sustain")
def _overlapping_sustain(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    tick = _tick(problem)
    found = _sustains(planner, problem, lambda start, code, length: start == tick)
    later = _sustains(planner, problem, lambda start, code, length: True)
    starts = [(event.tick, code) for _, event, code, _ in later]
    # Notes with no sustain are left out of _sustains, so look at every note too.
    if not planner.midi:
        section = planner.section(problem)
        starts += [
            (e.tick, (_numbers(e.value) or [-1])[0])
            for _, e in planner.find(
                lambda e: isinstance(e, ChartEvent) and e.section == section and e.kind == "N",
                group=section,
            )
            if isinstance(e, ChartEvent)
        ]
    fixed = False
    for index, event, code, length in found:
        again = min((t for t, c in starts if c == code and tick < t < tick + length), default=None)
        if again is not None:
            _set_length(planner, index, event, _end_before(planner, tick, again))
            fixed = True
    if not fixed:
        raise _Skip("The sustain was not found")
    return SAFE["overlapping-sustain"]


@_handles("baby-sustain")
def _baby_sustain(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    tick = _tick(problem)
    found = _sustains(
        planner,
        problem,
        lambda start, code, length: (
            start == tick and planner.seconds(start + length) - planner.seconds(start) < 0.1
        ),
    )
    if not found:
        raise _Skip("The sustain was not found")
    for index, event, _, _ in found:
        _set_length(planner, index, event, 0)
    return SAFE["baby-sustain"]


@_handles("broken-note")
def _broken_note(planner: _Planner, problem: Diagnostic, choice: str) -> str:
    tick = _tick(problem)
    key = planner.key(problem)
    track = planner.loaded().tracks.get(key)
    earlier = max((n.tick for n in track.notes if n.tick < tick), default=None) if track else None
    if earlier is None:
        raise _Skip("There is no note before it")
    drums = key.instrument is Instrument.DRUMS
    if planner.midi:
        name = planner.midi_track(problem)
        base = midi_codes.DIFFICULTY_BASES[key.difficulty]
        offsets = (
            midi_codes.FIVE_LANE_OFFSETS
            if drums
            else midi_codes.GHL_OFFSETS
            if key.instrument.value.startswith("ghl")
            else midi_codes.FRET_OFFSETS
        )
        pitches = {base + offset for offset in offsets}
        if drums and key.difficulty is Difficulty.EXPERT:
            pitches.add(midi_codes.DOUBLE_KICK_PITCH)
        notes = planner.find(
            lambda e: (
                isinstance(e, MidiNote)
                and e.track == name
                and e.tick == tick
                and e.pitch in pitches
            ),
            group=name,
            ticks=(tick, tick),
        )
        taken = {
            e.pitch
            for _, e in planner.find(
                lambda e: isinstance(e, MidiNote) and e.track == name and e.tick == earlier,
                group=name,
                ticks=(earlier, earlier),
            )
            if isinstance(e, MidiNote)
        }
    else:
        section = planner.section(problem)
        notes = planner.find(
            lambda e: (
                isinstance(e, ChartEvent)
                and e.section == section
                and e.tick == tick
                and e.kind == "N"
            ),
            group=section,
            ticks=(tick, tick),
        )
        taken = {
            (_numbers(e.value) or [-1])[0]
            for _, e in planner.find(
                lambda e: (
                    isinstance(e, ChartEvent)
                    and e.section == section
                    and e.tick == earlier
                    and e.kind == "N"
                ),
                group=section,
                ticks=(earlier, earlier),
            )
            if isinstance(e, ChartEvent)
        }
    if not notes:
        raise _Skip("The note was not found")
    for index, event in notes:
        if choice == "remove":
            planner.set(index, [])
            continue
        if isinstance(event, MidiNote):
            moved: ChartEvent | MidiEvent = replace(
                event, tick=earlier, length=event.length + tick - earlier
            )
            code = event.pitch
        else:
            assert isinstance(event, ChartEvent)
            moved = replace(event, tick=earlier)
            code = (_numbers(event.value) or [-1])[0]
        planner.set(index, [] if code in taken else [moved])
    if choice == "remove":
        return f"Remove the note at tick {tick}"
    return f"Move the note at tick {tick} onto the note at tick {earlier}"


# --- song.ini


def _ini_name(planner: _Planner) -> str:
    return next((name for name in planner.names if name.lower() == "song.ini"), "")


@_handles("extra-value")
def _extra_value(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    quoted = _QUOTED.search(problem.message)
    if quoted is None:
        raise _Skip("It does not say which value")
    planner.ini[quoted[1]] = None
    return f"Remove {quoted[1]}, as that instrument is not charted"


@_handles("invalid-value")
def _invalid_value(planner: _Planner, problem: Diagnostic, choice: str) -> str:
    names = _QUOTED.findall(problem.message)
    if "cannot both be on" in problem.message:
        other = "five_lane_drums" if choice == "pro_drums" else "pro_drums"
        planner.ini[other] = False
        return f"Turn off {other}, keeping {choice}"
    if not names:
        raise _Skip("It does not say which value")
    key = names[0]
    if key == "multiplier_note":
        planner.ini[key] = None
        return "Remove multiplier_note, which is not 103 or 116"
    number = _NUMBER.search(problem.message.rsplit(":", 1)[-1])
    if number is None:
        raise _Skip("The value was not found")
    planner.ini[key] = round(float(number[0]))
    return f"Round {key} to {round(float(number[0]))}"


@_handles("bad-star-power")
def _bad_star_power(planner: _Planner, problem: Diagnostic, choice: str) -> str:
    if choice == "remove":
        planner.ini["multiplier_note"] = None
        return "Remove multiplier_note"
    counts: Counter[int] = Counter(
        event.pitch
        for event in planner.all_events()
        if isinstance(event, MidiNote)
        and event.pitch in (midi_codes.STAR_POWER_PITCH, midi_codes.SOLO_PITCH)
    )
    if not counts:
        raise _Skip("The chart has no star power")
    used = (
        midi_codes.STAR_POWER_PITCH
        if counts[midi_codes.STAR_POWER_PITCH]
        else midi_codes.SOLO_PITCH
    )
    planner.ini["multiplier_note"] = used
    return f"Set multiplier_note to {used}"


@_handles("five-lane-note")
def _five_lane(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    planner.ini["five_lane_drums"] = True
    planner.ini["pro_drums"] = None
    return "Set five_lane_drums = True"


@_handles("bad-ini-line")
def _bad_ini_line(planner: _Planner, problem: Diagnostic, choice: str) -> str:
    quoted = re.search(r'"(.*)"$', problem.message)
    if quoted is None:
        raise _Skip("It does not say which line")
    (planner.ini_join if choice == "join" else planner.ini_remove).add(quoted[1].strip())
    return "Add the line to the one before" if choice == "join" else "Remove the line"


@_handles("invalid-metadata")
def _invalid_metadata(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    if not _ini_name(planner):
        raise _Skip("The file is not called song.ini")
    planner.ini_header = True
    return SAFE["invalid-metadata"]


@_handles("no-metadata")
def _no_metadata(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    if ini_files(planner.names):
        raise _Skip("There is a .ini file with another name. Rename it instead")
    planner.ini_create = True
    return SAFE["no-metadata"]


# --- Files


@_handles("invalid-chart")
def _invalid_chart(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    name = problem.source or ""
    new = "notes" + Path(name).suffix.lower()
    planner.rename_file(name, new)
    return f"Rename {name} to {new}"


@_handles("invalid-ini")
def _invalid_ini(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    name = problem.source or ""
    planner.rename_file(name, "song.ini")
    return f"Rename {name} to song.ini"


@_handles("invalid-audio")
def _invalid_audio(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    name = problem.source or ""
    stem, extension = os.path.splitext(name)
    extension = extension.lower()
    if extension not in _AUDIO_TYPES:
        raise _Skip(f"{extension or 'No extension'} is not a type of audio games play")
    if stem.lower() in _AUDIO_NAMES:  # Only the case is wrong.
        new = stem.lower() + extension
    else:
        others = [
            n
            for n in planner.names
            if n != name
            and os.path.splitext(n)[1].lower() in _AUDIO_TYPES
            and os.path.splitext(n)[0].lower() not in ("preview", "crowd")
        ]
        if others:
            raise _Skip(f"Which part of the song {name} is cannot be told from its name")
        new = "song" + extension  # The song's only audio.
    planner.rename_file(name, new)
    return f"Rename {name} to {new}"


@_handles("multiple-chart")
def _multiple_chart(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    keep = choose_chart(planner.names)
    others = [n for n in planner.names if n.lower().endswith((".chart", ".mid")) and n != keep]
    for name in others:
        planner.remove_file(name, f"games load {keep}")
    return f"Keep {keep}, and remove {', '.join(others)}"


@_handles("multiple-ini-files")
def _multiple_ini(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    keep = _ini_name(planner)
    if not keep:
        raise _Skip("None of them is called song.ini")
    others = [n for n in ini_files(planner.names) if n != keep]
    for name in others:
        planner.remove_file(name, f"games read {keep}")
    return f"Keep {keep}, and remove {', '.join(others)}"


def _keep_one(planner: _Planner, names: list[str], choice: str) -> str:
    if len(names) < 2:
        raise _Skip("There is only one file")
    paths = [planner.folder / name for name in names]
    if choice == "newest":
        keep = max(paths, key=lambda path: path.stat().st_mtime)
    else:
        keep = max(paths, key=lambda path: path.stat().st_size)
    for path in paths:
        if path != keep:
            planner.remove_file(path.name, f"{keep.name} is kept")
    return f"Keep {keep.name}, and remove {', '.join(p.name for p in paths if p != keep)}"


@_handles("multiple-album-art")
def _multiple_album(planner: _Planner, problem: Diagnostic, choice: str) -> str:
    names = [n for n in planner.names if n in _ALBUM_NAMES]
    return _keep_one(planner, names, choice)


@_handles("multiple-video")
def _multiple_video(planner: _Planner, problem: Diagnostic, choice: str) -> str:
    names = [n for n in planner.names if n.startswith("video.") and n[5:] in _VIDEO_TYPES]
    return _keep_one(planner, names, choice)


@_handles("multiple-audio")
def _multiple_audio(planner: _Planner, problem: Diagnostic, choice: str) -> str:
    stems = [stem.strip() for stem in problem.message.split(":", 1)[-1].split(",")]
    done = []
    for stem in stems:
        names = [
            n for n in planner.names if os.path.splitext(n) in [(stem, t) for t in _AUDIO_TYPES]
        ]
        done.append(_keep_one(planner, names, choice))
    return "; ".join(done)


# --- Images


@_handles("album-art-size", "background-size")
def _image_size(planner: _Planner, problem: Diagnostic, _choice: str) -> str:
    name = problem.source or ""
    if name in planner.files:
        raise _Skip("The image is already being changed")
    planner.files[name] = resize_image(planner.folder / name)
    return SAFE[problem.code]
