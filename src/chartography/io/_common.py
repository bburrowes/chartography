"""Helpers shared by the chart readers.

Where the format documents and scan-chart (https://github.com/Geomitron/scan-chart,
MIT licence) disagree, the readers follow scan-chart, which has been checked
against Clone Hero.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import replace
from typing import Final

from chartography.errors import Diagnostic, Severity
from chartography.model import (
    Difficulty,
    DrumFlag,
    DrumNote,
    DrumPad,
    FretNote,
    Metadata,
    Phrase,
    PhraseKind,
    Section,
    Song,
    TextEvent,
)
from chartography.model.notes import held_lengths

_SECTION_EVENT: Final = re.compile(r"(?:section[ _]|prc_)(.*)", re.DOTALL)
_MIX_EVENT: Final = re.compile(r"\s*mix[ _]([0-3])[ _]drums[0-5](d|dnoflip|)\s*")


class Problems:
    """Collects diagnostics, reporting each kind once per section."""

    def __init__(self) -> None:
        self._found: dict[tuple[str, str], tuple[Diagnostic, int]] = {}

    def add(
        self,
        code: str,
        message: str,
        *,
        source: str,
        tick: int | None = None,
        severity: Severity = Severity.WARNING,
    ) -> None:
        """Record a problem, or count it if it has been seen before."""
        first, count = self._found.get(
            (source, message), (Diagnostic(severity, code, message, tick, source), 0)
        )
        self._found[source, message] = (first, count + 1)

    def diagnostics(self) -> list[Diagnostic]:
        """List the problems, noting how often each one happened."""
        return [
            replace(item, message=f"{item.message} ({count} times)") if count > 1 else item
            for item, count in self._found.values()
        ]


def without_brackets(text: str) -> str:
    """Remove one pair of surrounding square brackets."""
    return text[1:-1] if len(text) >= 2 and text[0] == "[" and text[-1] == "]" else text


def add_global_text(song: Song, tick: int, text: str) -> None:
    """Add a global text event as a practice section or as plain text."""
    if section := _SECTION_EVENT.fullmatch(text):
        song.sections.append(Section(tick, section[1].strip()))
    else:
        song.events.append(TextEvent(tick, text))


def add_disco_flip(
    notes: list[DrumNote], events: Iterable[TextEvent], difficulty: Difficulty | None
) -> list[DrumNote]:
    """Mark red and yellow pro drum notes in the sections that flip them.

    ``difficulty`` limits which events count, for MIDI tracks that hold the
    events of every difficulty.
    """
    changes = []
    for event in events:
        match = _MIX_EVENT.fullmatch(event.text)
        if match and (difficulty is None or int(match[1]) == difficulty):
            changes.append((event.tick, match[2] == "d"))
    if not any(on for _, on in changes):
        return notes
    changes.sort(key=lambda item: item[0])
    ticks = [tick for tick, _ in changes]
    result = []
    for note in notes:
        index = bisect_right(ticks, note.tick) - 1
        if index >= 0 and changes[index][1]:
            pads = tuple(
                (pad, length, flags | DrumFlag.DISCO_FLIP)
                if pad in (DrumPad.RED, DrumPad.YELLOW)
                else (pad, length, flags)
                for pad, length, flags in note.pads
            )
            note = DrumNote(note.tick, pads)
        result.append(note)
    return result


def hopo_threshold(metadata: Metadata, resolution: int, default: int) -> int:
    """Apply the HOPO settings in ``song.ini`` to the default for a file format."""
    if metadata.hopo_frequency is not None:
        return metadata.hopo_frequency
    return resolution // 2 + 1 if metadata.eighth_note_hopo else default


def fix_held_lanes(notes: list[FretNote]) -> tuple[list[FretNote], list[int]]:
    """Resolve lanes that are played while held, and list where that happens."""
    fixed = []
    changed = []
    for note, lengths in zip(notes, held_lengths(notes), strict=True):
        lanes = tuple((lane, length) for (lane, _), length in zip(note.lanes, lengths, strict=True))
        if lanes != note.lanes:
            changed.append(note.tick)
            note = replace(note, lanes=lanes)
        fixed.append(note)
    return fixed, changed


def fix_held_pads(notes: list[DrumNote]) -> list[DrumNote]:
    """Resolve pads that are hit while the same pad is held."""
    fixed = []
    for note, lengths in zip(notes, held_lengths(notes), strict=True):
        pads = tuple(
            (pad, length, flags) for (pad, _, flags), length in zip(note.pads, lengths, strict=True)
        )
        fixed.append(note if pads == note.pads else DrumNote(note.tick, pads))
    return fixed


def fix_overlaps(phrases: Iterable[Phrase], source: str, problems: Problems) -> list[Phrase]:
    """Resolve star power phrases and solos that overlap, as Clone Hero does.

    A phrase ends where the next of its kind starts, and the next one lasts
    until the later of the two ends. Of several that start together, the
    longest is kept. Phrases of other kinds are not changed.
    """
    result = []
    by_kind: dict[PhraseKind, list[Phrase]] = {}
    for phrase in phrases:
        if phrase.kind in (PhraseKind.STAR_POWER, PhraseKind.SOLO):
            by_kind.setdefault(phrase.kind, []).append(phrase)
        else:
            result.append(phrase)
    for same in by_kind.values():
        fixed: list[Phrase] = []
        for phrase in sorted(same, key=lambda item: (item.tick, -item.length)):
            if fixed and fixed[-1].end > phrase.tick:
                before = fixed[-1]
                # One shared tick is normal, since some phrases include their end.
                if before.end - 1 > phrase.tick:
                    problems.add(
                        "overlapping-phrases",
                        "Phrase starts before the last one ends",
                        source=source,
                        tick=phrase.tick,
                    )
                if before.tick == phrase.tick:
                    continue
                fixed[-1] = replace(before, length=phrase.tick - before.tick)
                if before.end - 1 > phrase.tick:
                    length = max(phrase.length, before.end - phrase.tick)
                    phrase = replace(phrase, length=length)
            fixed.append(phrase)
        result += fixed
    return sorted(result, key=lambda item: item.tick)
