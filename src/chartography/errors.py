"""Exceptions and the diagnostics recorded while reading or validating charts."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ChartError(Exception):
    """Base class for every error raised by chartography."""


class ChartParseError(ChartError):
    """A chart is too damaged to load at all.

    Smaller problems do not raise. They are recorded in ``Song.diagnostics``.
    """


class MissingDependencyError(ChartError, ImportError):
    """An optional dependency is needed but not installed."""


class Severity(Enum):
    """How serious a diagnostic is."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class Diagnostic:
    """One problem found in a chart.

    Attributes:
        severity: How serious the problem is.
        code: Short stable identifier, suitable for filtering.
        message: Explanation for a person.
        tick: Position of the problem, or ``None`` if it has no position.
        source: Section or MIDI track it came from, if known.

    Example:
        >>> problem = Diagnostic(Severity.WARNING, "unknown-note", "Unknown note type 9", tick=768)
        >>> problem.code
        'unknown-note'
    """

    severity: Severity
    code: str
    message: str
    tick: int | None = None
    source: str | None = None
