"""Planned changes to files, and saving them safely."""

from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import dataclass, field
from os import PathLike
from pathlib import Path

from chartography.errors import ChartError


@dataclass(frozen=True, slots=True)
class FileEdit:
    """A change to one file that has not been saved yet.

    Attributes:
        path: File to change.
        before: Contents when the change was planned, or ``None`` if the file
            does not exist yet and saving creates it.
        after: Contents to write.
        changes: What is different, one line for each change.

    Example:
        >>> edit = FileEdit(Path("song.ini"), b"a = 1", b"a = 2", ("a: 1 -> 2",))
        >>> edit.changed
        True
        >>> print(edit)
        song.ini
          a: 1 -> 2
        >>> FileEdit(Path("song.ini"), None, b"a = 1").creates
        True
    """

    path: Path
    before: bytes | None = field(repr=False)
    after: bytes = field(repr=False)
    changes: tuple[str, ...] = ()

    @property
    def changed(self) -> bool:
        """Whether saving would change the file.

        Returns:
            ``False`` if the file is already as asked.

        Example:
            >>> FileEdit(Path("song.ini"), b"a = 1", b"a = 1").changed
            False
        """
        return self.before != self.after

    @property
    def creates(self) -> bool:
        """Whether saving would create a new file.

        Returns:
            ``True`` if the file did not exist when the change was planned.

        Example:
            >>> FileEdit(Path("song.ini"), b"a = 1", b"a = 2").creates
            False
        """
        return self.before is None

    def __str__(self) -> str:
        """Describe the change over several lines."""
        return "\n  ".join([str(self.path), *(self.changes or ("no changes",))])

    def save(self, *, backup: str | PathLike[str] | None = None) -> None:
        """Write the change to disk.

        The file is replaced in one step, so it is never left half written. Does
        nothing if there is nothing to change.

        Args:
            backup: Folder to copy the original file to first. It is kept under
                its full path, so files from many songs can share one folder. If
                the file is already there, that older copy is kept. A new file
                has nothing to copy.

        Raises:
            ChartError: If the file has changed since the edit was planned, or
                has been made since an edit that creates it was planned.
            OSError: If the file cannot be written.

        Example:
            >>> edit.save(backup="D:/Pack backup")  # doctest: +SKIP
        """
        if not self.changed:
            return
        if self.before is None:
            if self.path.exists():
                raise ChartError(f"the file was made after this edit was planned: {self.path}")
        elif self.path.read_bytes() != self.before:
            raise ChartError(f"the file has changed since this edit was planned: {self.path}")
        if backup is not None and self.before is not None:
            full = self.path.resolve()
            drive = "".join(c if c.isalnum() else "_" for c in full.drive.rstrip(":"))
            copy = _long(Path(backup, drive, *full.parts[1:]))
            if not copy.exists():
                copy.parent.mkdir(parents=True, exist_ok=True)
                _replace(copy, self.before)
        _replace(_long(self.path), self.after)


def _long(path: Path) -> Path:
    """Allow paths over 260 characters on Windows, which song folders easily reach."""
    full = str(path.resolve())
    if sys.platform != "win32" or full.startswith("\\\\?\\"):
        return path
    if full.startswith("\\\\"):  # A shared folder on another computer.
        return Path("\\\\?\\UNC" + full[1:])
    return Path("\\\\?\\" + full)


def _replace(path: Path, data: bytes) -> None:
    """Write a file under a temporary name, then move it into place."""
    handle, name = tempfile.mkstemp(prefix=".chartography-", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        # Temporary files are private, so take over the usual permissions.
        os.chmod(name, path.stat().st_mode if path.exists() else 0o644)
        os.replace(name, path)
    except BaseException:
        os.unlink(name)
        raise
