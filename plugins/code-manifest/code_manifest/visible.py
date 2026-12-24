"""Characters a person cannot see, or that change the order text is read in, written out as \\uXXXX."""

from __future__ import annotations

import unicodedata

# Drawn as nothing or as a blank, yet not controls, formats or spaces by their category.
_BLANK = frozenset("\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0")
# Joiners: part of how several scripts and emoji are written, between characters that are not ASCII.
_JOINERS = frozenset("\u200c\u200d")


def _plain_neighbour(text: str, at: int) -> bool:
    """True when the character at this place is a seen one outside ASCII."""
    if not 0 <= at < len(text):
        return False
    return not text[at].isascii() and unicodedata.category(text[at])[0] not in "CZ"


def _unseen(text: str, at: int) -> bool:
    char = text[at]
    if char == " " or unicodedata.category(char) == "Cs":
        # Half of a pair is not text at all: the page refuses it, as before.
        return False
    code = ord(char)
    if 0xFE00 <= code <= 0xFE0F or 0xE0100 <= code <= 0xE01EF:
        # A variation selector changes how an emoji or an ideograph looks; after ASCII it shows nothing.
        return at == 0 or text[at - 1].isascii()
    if char in _JOINERS:
        return not (_plain_neighbour(text, at - 1) and _plain_neighbour(text, at + 1))
    return char in _BLANK or unicodedata.category(char)[0] in "CZ"


def written(text: str, keep: str = "\t\n\r") -> str:
    """Text with every unseen character written out; letters of right-to-left scripts stay as they are."""
    if text.isascii() and text.isprintable():
        return text
    return "".join(
        c if c in keep or not _unseen(text, at) else f"\\u{ord(c):04x}" for at, c in enumerate(text)
    )
