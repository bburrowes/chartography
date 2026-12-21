"""Editing the lines of a text file without disturbing the rest."""

from __future__ import annotations

import codecs
from dataclasses import dataclass

from chartography.errors import ChartError


@dataclass(slots=True)
class TextFile:
    """The lines of a file, and what is needed to write them back unchanged."""

    lines: list[str]  # Each with its line ending.
    encoding: str
    mark: bytes
    newline: str

    def encode(self) -> bytes:
        """Turn the lines back into bytes, adding any line endings between them."""
        last = len(self.lines) - 1
        text = "".join(
            line if index == last or split_ending(line)[1] else line + self.newline
            for index, line in enumerate(self.lines)
        )
        try:
            return self.mark + text.encode(self.encoding, "surrogateescape")
        except UnicodeEncodeError as error:
            letters = error.object[error.start : error.end]
            raise ChartError(f"the file's encoding cannot store {letters!r}") from error


def read_text(data: bytes) -> TextFile:
    """Split a file into lines. Bytes that make no sense are kept, not replaced."""
    mark, encoding = b"", "utf-8"
    for start, name in (
        (codecs.BOM_UTF8, "utf-8"),
        (codecs.BOM_UTF16_LE, "utf-16-le"),
        (codecs.BOM_UTF16_BE, "utf-16-be"),
    ):
        if data.startswith(start):
            mark, encoding = start, name
    body = data[len(mark) :]
    if encoding == "utf-8":
        try:
            body.decode()
        except UnicodeDecodeError:
            encoding = "cp1252"
    try:
        lines = body.decode(encoding, "surrogateescape").splitlines(keepends=True)
    except UnicodeDecodeError as error:
        raise ChartError("the file's text is damaged, so it cannot be edited") from error
    ending = split_ending(lines[0])[1] if lines else ""
    text = TextFile(lines, encoding, mark, ending or "\r\n")
    if text.encode() != data:
        raise ChartError("the file's text is damaged, so it cannot be edited")
    return text


def split_ending(line: str) -> tuple[str, str]:
    """Separate a line from its line ending."""
    content = (line.splitlines() or [""])[0]
    return content, line[len(content) :]


def check_single_line(text: str, what: str) -> None:
    """Refuse text that would be read back as more than one line."""
    if text.splitlines() not in ([], [text]):
        raise ValueError(f"{what} must be a single line, got {text!r}")
