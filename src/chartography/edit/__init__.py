"""Standardising charts before release: ``song.ini``, chart files and images.

This is for charters preparing their own songs. Do not use it on charts that are
already released. Games identify a song by its notes, tempo, star power and song
information, so an edited copy no longer matches everyone else's, and has its own
leaderboard and scores.

Nothing here writes to disk straight away. Each function returns a ``FileEdit``
that says what would change, and calling its ``save`` method makes the change.
Everything that was not asked to change stays exactly as it was, down to the
encoding and line endings.

To work through a whole pack, use ``chartography.library.edit``.

Example:
    >>> from chartography.edit import edit_ini
    >>> change = edit_ini("My pack/Example", {"genre": "Metal"})  # doctest: +SKIP
    >>> print(change)  # doctest: +SKIP
    My pack/Example/song.ini
      genre: Rock -> Metal
    >>> change.save(backup="Backup")  # doctest: +SKIP
"""

from chartography.edit.chart import ChartEvent, edit_chart
from chartography.edit.explicit import mark_explicit
from chartography.edit.files import FileEdit
from chartography.edit.images import replace_image, resize_image, resize_images
from chartography.edit.ini import edit_ini
from chartography.edit.midi import MidiEvent, MidiNote, MidiText, edit_midi

__all__ = [
    "ChartEvent",
    "FileEdit",
    "MidiEvent",
    "MidiNote",
    "MidiText",
    "edit_chart",
    "edit_ini",
    "edit_midi",
    "mark_explicit",
    "replace_image",
    "resize_image",
    "resize_images",
]
