"""Helpers shared by the chart readers."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Final

from chartography.errors import Diagnostic, Severity
from chartography.model import Metadata, Section, Song, TextEvent

_SECTION_EVENT: Final = re.compile(r"(?:section[ _]|prc_)(.*)", re.DOTALL)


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


def hopo_threshold(metadata: Metadata, resolution: int, default: int) -> int:
    """Apply the HOPO settings in ``song.ini`` to the default for a file format."""
    if metadata.hopo_frequency is not None:
        return metadata.hopo_frequency
    return resolution // 2 if metadata.eighth_note_hopo else default
