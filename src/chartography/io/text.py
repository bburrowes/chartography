"""Decoding of text files with unknown encodings."""

from __future__ import annotations

import codecs


def decode_text(data: bytes) -> str:
    r"""Decode the bytes of a ``.chart`` or ``.ini`` file.

    Handles UTF-8 with or without a byte order mark, UTF-16, and Windows-1252
    as a last resort. Any byte order mark is removed.

    Args:
        data: Complete contents of the file.

    Returns:
        The decoded text.

    Example:
        >>> decode_text(b"\xef\xbb\xbf[Song]")
        '[Song]'
    """
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")
