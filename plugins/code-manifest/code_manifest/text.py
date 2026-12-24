"""Message texts from data/messages.json, filled by __TOKEN__ placeholders."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .names import printable

_MESSAGES = json.loads((Path(__file__).parent / "data" / "messages.json").read_text(encoding="utf-8"))
_TOKEN = re.compile(r"__([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*)__")
# Values that come from a file name or from code: each stays on its line and steers no terminal.
_NAMES = frozenset(["file", "files", "function", "name"])


def substitute(template: str, **values: object) -> str:
    """Fill a template; its tokens and the given names must match exactly."""
    wanted = set(_TOKEN.findall(template))
    given = {k.upper() for k in values}
    if wanted != given:
        raise ValueError("tokens " + str(sorted(wanted)) + " but got " + str(sorted(given)))
    return _TOKEN.sub(lambda m: str(values[m.group(1).lower()]), template)


def say(key: str, **values: object) -> str:
    """The message named key, filled with values."""
    named = {k: printable(str(v)) if k in _NAMES else v for k, v in values.items()}
    return substitute(_MESSAGES[key], **named)
