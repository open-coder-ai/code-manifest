"""Characters a person cannot see, or that change the order text is read in, written out as \\uXXXX."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

# Drawn as nothing or as a blank, yet not controls, formats or spaces by their category.
_BLANK = frozenset("\u034f\u115f\u1160\u17b4\u17b5\u2800\u3164\uffa0")
# Joiners: part of how several scripts and emoji are written, between characters that are not ASCII.
_JOINERS = frozenset("\u200c\u200d")


@lru_cache(maxsize=4)
def _look_at(keep: str) -> re.Pattern:
    """The characters that may need writing out: all but what is plainly seen (ASCII and Latin letters)."""
    return re.compile(f"[^ -~\\u00a1-\\u00ac\\u00ae-\\u02ff{re.escape(keep)}]")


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

    def one(found: re.Match) -> str:
        return f"\\u{ord(found[0]):04x}" if _unseen(found.string, found.start()) else found[0]

    return _look_at(keep).sub(one, text)
