"""The data of the whole-repository commands, and text made safe to show."""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

from ..text import substitute

_FOLDER = Path(__file__).parent.parent / "data"


def _load(name: str) -> dict:
    """One data file of this package."""
    return json.loads((_FOLDER / name).read_text(encoding="utf-8"))


RULES = _load("whole.json")
PROMPT = _load("whole_prompt.json")
PRICE = _load("whole_price.json")
PAGE = _load("whole_page.json")
FRONT = _load("whole_front.json")
CLIENT = _load("whole_client.json")
ACTS = _load("whole_acts.json")


class WholeError(RuntimeError):
    """A command cannot go on; the message says why."""


def message(key: str, **values: object) -> str:
    """The message named key, filled with values."""
    return substitute(RULES["messages"][key], **values)


def hidden(char: str) -> bool:
    """True for a character a person cannot see, or that moves or breaks the line it stands in."""
    return char != " " and unicodedata.category(char)[0] in "CZ"


def printable(text: str, keep: str = "") -> str:
    """Text with every hidden character written out, so that it stays on its line and steers no terminal."""
    if text.isascii() and text.isprintable():
        return text
    return "".join(c if c in keep or not hidden(c) else f"\\u{ord(c):04x}" for c in text)
