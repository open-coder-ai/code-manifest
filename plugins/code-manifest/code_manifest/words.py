"""Judgement-word scan: report text describes what code does and never judges it."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .text import say

FLOOR = json.loads((Path(__file__).parent / "data" / "floor.json").read_text(encoding="utf-8"))
_WORDS = re.compile(r"\b(" + "|".join(FLOOR["judgement_words"]) + r")\b", re.IGNORECASE)
_CODE_KEYS = set(FLOOR["code_keys"])
# The names of a change-log heading hold a judgement word and judge nothing.
_PLAIN = re.compile(r"\b(?:" + "|".join(map(re.escape, FLOOR["plain_phrases"])) + r")\b", re.IGNORECASE)


def scan(value: object, path: str = "") -> list[str]:
    """Problems for every prose string below value that holds a judgement word."""
    found: list[str] = []
    if isinstance(value, str):
        for m in _WORDS.finditer(_PLAIN.sub(" ", value)):
            found.append(say("problem_words", path=path, word=repr(m.group(1))))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            found += scan(v, path + "[" + str(i) + "]")
    elif isinstance(value, dict):
        for k, v in value.items():
            if k not in _CODE_KEYS:
                found += scan(v, path + "." + k if path else k)
    return found
