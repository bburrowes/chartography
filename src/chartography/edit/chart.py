"""Changing the events in ``.chart`` files."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from os import PathLike
from pathlib import Path
from typing import Final

from chartography.edit._text import TextFile, check_single_line, read_text, split_ending
from chartography.edit.files import FileEdit
from chartography.io import _find
from chartography.io.chart_reader import read_chart

_EVENT: Final = re.compile(r"(\s*)([0-9]+)\s*=\s*(\S+)[ \t]*(.*?)\s*")
_VALUE: Final = re.compile(r"(\s*(\S+)\s*=\s*)(.*?)(\s*)")

_Header = Mapping[str, str | int | float | None]


@dataclass(frozen=True, slots=True)
class ChartEvent:
    """One line of a ``.chart`` file, as written.

    Attributes:
        section: Section it is in, such as ``Events`` or ``ExpertSingle``.
        tick: Position.
        kind: Type code: ``N`` for notes, ``S`` for phrases, ``E`` for text,
            ``B`` for tempo or ``TS`` for time signatures.
        value: The rest of the line, such as ``0 96`` for a green note that lasts
            96 ticks.

    Example:
        >>> event = ChartEvent("Events", 768, "E", '"section Intro"')
        >>> event.text
        'section Intro'
    """

    section: str
    tick: int
    kind: str
    value: str = ""

    @property
    def text(self) -> str:
        """The value without any quotes around it.

        Returns:
            The text of an ``E`` event. Other values have no quotes to remove.

        Example:
            >>> ChartEvent("Events", 0, "E", '"lyric Hel-"').text
            'lyric Hel-'
        """
        value = self.value
        return value[1:-1] if len(value) >= 2 and value[0] == value[-1] == '"' else value

    def with_text(self, text: str) -> ChartEvent:
        """Copy the event with different text, keeping any quotes around it.

        Args:
            text: New text.

        Returns:
            The new event.

        Example:
            >>> ChartEvent("Events", 0, "E", '"section intro"').with_text("section Intro").value
            '"section Intro"'
        """
        return replace(self, value=text if self.text == self.value else f'"{text}"')


def edit_chart(
    path: str | PathLike[str],
    change: Callable[[ChartEvent], ChartEvent | Iterable[ChartEvent] | None] | None = None,
    *,
    add: Iterable[ChartEvent] = (),
    header: _Header | None = None,
    drop_bad_lines: bool = False,
    create: bool = False,
) -> FileEdit:
    """Plan changes to the events in a ``.chart`` file.

    Every line that is not changed stays exactly as it is, including events that
    chartography does not know. For ``.mid`` charts, use ``edit_midi``.

    Args:
        path: Song folder or ``.chart`` file.
        change: Called with each event outside the ``[Song]`` section. Returns
            the event to keep it, a changed copy, several events to replace it
            with, or ``None`` to remove it. Events cannot move to another section.
        add: New events, for sections that already exist unless ``create`` is set.
        header: New values for the ``[Song]`` section. ``None`` removes one.
        drop_bad_lines: Remove lines in event sections that are not events,
            which games skip. Blank lines are kept.
        create: Make the sections that ``add`` needs and the chart does not have,
            such as ``HardSingle`` for a new difficulty. They go at the end of the file.

    Returns:
        The planned change. Call ``save`` on it to write it.

    Raises:
        FileNotFoundError: If the path does not exist or has no chart.
        ValueError: If the song uses a ``.mid`` file, or an event could not be
            written as asked.
        ChartError: If the chart could not be loaded with these changes.

    Example:
        >>> def tidy(event):
        ...     if event.text.startswith("section "):
        ...         return event.with_text(event.text.replace("_", " "))
        ...     return event
        >>> edit = edit_chart("My pack/Example", tidy)  # doctest: +SKIP
        >>> edit.changes  # doctest: +SKIP
        ('[Events] 768 = E "section Solo_1" -> 768 = E "section Solo 1"',)
    """
    path, _ = _find(Path(path))
    if path.suffix.lower() != ".chart":
        raise ValueError(f"not a .chart file, so use edit_midi: {path}")
    before = path.read_bytes()
    text = read_text(before)
    new: dict[str, list[ChartEvent]] = {}
    for event in add:
        _check_event(event, event.section)
        new.setdefault(event.section, []).append(event)
    values = dict(header or {})

    notes: list[str] = []
    lines: list[str] = []
    for name, block in _sections(text.lines):
        if name == "Song":
            lines += _edit_header(block, values, text, notes)
            values = {}
        elif not name or (change is None and name not in new and not drop_bad_lines):
            lines += block
        else:
            lines += _edit_events(
                name, block, change, new.pop(name, []), text, notes, drop_bad_lines
            )
    if new and not create:
        raise ValueError(f"the chart has no section called {next(iter(new))!r}")
    if new and lines and not split_ending(lines[-1])[1]:
        lines[-1] += text.newline
    for name, events in new.items():
        lines += _new_section(name, events, text, notes)
    if not notes:
        return FileEdit(path, before, before)
    text.lines = lines
    after = text.encode()
    read_chart(after)  # Raises if the chart no longer loads.
    return FileEdit(path, before, after, tuple(notes))


def _new_section(
    name: str, events: list[ChartEvent], text: TextFile, notes: list[str]
) -> list[str]:
    """Write a section that the chart did not have."""
    check_single_line(name, "section")
    if not name or name != name.strip() or "[" in name or "]" in name:
        raise ValueError(f"not a usable section name: {name!r}")
    notes.append(f"[{name}] added with {len(events)} events")
    ordered = sorted(events, key=lambda event: event.tick)
    body = [f"  {_format(event)}" for event in ordered]
    return [line + text.newline for line in (f"[{name}]", "{", *body, "}")]


def _sections(lines: list[str]) -> list[tuple[str, list[str]]]:
    """Split a chart before each section header."""
    blocks: list[tuple[str, list[str]]] = [("", [])]
    for line in lines:
        bare = line.strip()
        if bare and bare[0] == "[" and bare[-1] == "]":
            blocks.append((bare[1:-1], []))
        blocks[-1][1].append(line)
    return blocks


def _end(block: list[str]) -> int:
    """Find where new lines go: before the closing bracket."""
    return next((i for i, line in enumerate(block) if line.strip() == "}"), len(block))


def _edit_events(
    name: str,
    block: list[str],
    change: Callable[[ChartEvent], ChartEvent | Iterable[ChartEvent] | None] | None,
    new: list[ChartEvent],
    text: TextFile,
    notes: list[str],
    drop_bad_lines: bool = False,
) -> list[str]:
    end = _end(block)
    body: list[tuple[int, str]] = []
    tick = -1
    moved = bool(new)
    for line in block[:end]:
        content = split_ending(line)[0]
        match = _EVENT.fullmatch(content)
        if match is None:
            bare = content.strip()
            if drop_bad_lines and bare and bare != "{" and not bare.startswith("["):
                notes.append(f"[{name}] removed unreadable line {bare!r}")
                continue
            body.append((tick, line))  # Stays with the event before it.
            continue
        event = ChartEvent(name, int(match[2]), match[3], match[4])
        tick = event.tick
        result = event if change is None else change(event)
        if result == event:
            body.append((tick, line))
            continue
        if result is None:
            result = []
        kept = [result] if isinstance(result, ChartEvent) else list(result)
        for item in kept:
            _check_event(item, name)
            moved |= item.tick != tick
            written = line if item == event else match[1] + _format(item) + text.newline
            body.append((item.tick, written))
        after = ", ".join(map(_format, kept)) or "removed"
        notes.append(f"[{name}] {_format(event)} -> {after}")
    for event in new:
        body.append((event.tick, f"  {_format(event)}{text.newline}"))
        notes.append(f"[{name}] added {_format(event)}")
    if moved:
        body.sort(key=lambda item: item[0])
    return [line for _, line in body] + block[end:]


def _check_event(event: ChartEvent, section: str) -> None:
    if event.section != section:
        raise ValueError(f"an event cannot move from [{section}] to [{event.section}]")
    if event.section == "Song":
        raise ValueError("use header to change the [Song] section")
    if event.tick < 0:
        raise ValueError(f"tick must not be negative, got {event.tick}")
    if event.kind.split() != [event.kind]:
        raise ValueError(f"not a usable type code: {event.kind!r}")
    check_single_line(event.value, "value")


def _format(event: ChartEvent) -> str:
    return f"{event.tick} = {event.kind} {event.value}".rstrip()


def _edit_header(block: list[str], values: _Header, text: TextFile, notes: list[str]) -> list[str]:
    """Change the values in the ``[Song]`` section."""
    end = _end(block)
    seen = set()
    lines = []
    for line in block[:end]:
        content, ending = split_ending(line)
        match = _VALUE.fullmatch(content)
        if match is None or match[2] not in values:
            lines.append(line)
            continue
        key, old, value = match[2], match[3], values[match[2]]
        seen.add(key)
        if value is None:
            notes.append(f"[Song] {key}: removed (was {old})")
            continue
        new = _quote(key, value, old.startswith('"') if old else isinstance(value, str))
        if new == old:
            lines.append(line)
            continue
        lines.append(f"{match[1]}{new}{match[4]}{ending}")
        notes.append(f"[Song] {key}: {old} -> {new}")
    for key, value in values.items():
        if value is None or key in seen:
            continue
        if key.split() != [key] or "=" in key:
            raise ValueError(f"not a usable key: {key!r}")
        new = _quote(key, value, isinstance(value, str))
        lines.append(f"  {key} = {new}{text.newline}")
        notes.append(f"[Song] {key}: added as {new}")
    return lines + block[end:]


def _quote(key: str, value: str | int | float, quoted: bool) -> str:
    check_single_line(str(value), key)
    return f'"{value}"' if quoted else str(value)
