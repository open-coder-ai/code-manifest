"""File names as git holds them: any bytes, shown on one line, and found again by what is shown."""

from __future__ import annotations

import os
import re
import unicodedata

# A byte that is no UTF-8 is shown as <ff>; a "<" that would read as such a byte is shown as <3c>.
_SHOWN_BYTE = re.compile(r"<([0-9a-f]{2})>")
_AMBIGUOUS = re.compile(r"<(?=[0-9a-f]{2}>)")
_BAD_BYTE = re.compile("[\udc80-\udcff]")
# A longer name is not handed to git as an argument: Windows takes 32767 characters for a whole command.
LONGEST_ARGUMENT = 4000
_WINDOWS = os.name == "nt"


def decode(raw: bytes) -> str:
    """Bytes from git as text that gives the same bytes back."""
    return raw.decode("utf-8", "surrogateescape")


def shown(name: str) -> str:
    """The name a report holds for a decoded one: valid text, and no two names alike."""
    escaped = _AMBIGUOUS.sub("<3c>", name)
    return _BAD_BYTE.sub(lambda m: f"<{ord(m[0]) - 0xDC00:02x}>", escaped)


def real(name: str) -> str:
    """The decoded name that is shown as this one."""
    return _SHOWN_BYTE.sub(
        lambda m: chr(int(m[1], 16)) if m[1] == "3c" else chr(0xDC00 + int(m[1], 16)), name
    )


def unchanged(name: str) -> bool:
    """True when the name shown is the name git holds and short enough to be an argument."""
    return len(name) <= LONGEST_ARGUMENT // 4 and not _SHOWN_BYTE.search(name)


def argument(name: str) -> str | bytes | None:
    """A decoded name as an argument for git; None when this system cannot pass it."""
    raw = name.encode("utf-8", "surrogateescape")
    if len(raw) > LONGEST_ARGUMENT:
        return None
    if not _WINDOWS:
        return raw
    # git on Windows takes a "\" in an argument for a "/", and would look for another file.
    return None if _BAD_BYTE.search(name) or "\\" in name else name


def hidden(char: str) -> bool:
    """True for a character a person cannot see, or that moves or breaks the line it stands in."""
    return char != " " and unicodedata.category(char)[0] in "CZ"


def printable(text: str, keep: str = "") -> str:
    """Text with every hidden character written out, so that it stays on its line and steers no terminal."""
    if text.isascii() and text.isprintable():
        return text
    return "".join(c if c in keep or not hidden(c) else f"\\u{ord(c):04x}" for c in text)
