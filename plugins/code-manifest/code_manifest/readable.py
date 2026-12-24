"""The limits under which a language with braces is read, the same for one change and a whole repository."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from .blanking import blank

LIMITS = json.loads((Path(__file__).parent / "data" / "whole.json").read_text(encoding="utf-8"))["limits"]
TOO_LARGE = "too many lines, braces and definitions together"
# A string or a comment on one line; one that does not end takes the rest of the line.
_LITERAL = re.compile(
    r"""(?P<comment>//[^\n]*|/\*(?:(?!\*/)[^\n])*(?:\*/)?)|(?P<q>["'`])(?:\\.|(?!(?P=q))[^\\\n])*(?P<end>(?P=q))?"""
)
# Where JavaScript may start a regular expression.
_SLASH = re.compile(r"[=(,:!&|?{;\[][ \t]*/")


def _unclosed(text: str, language: str) -> tuple[int, int]:
    """(comments, strings): how many openings have no end after them."""
    comments = text[text.rfind("*/") + 1 :].count("/*") if language != "shell" else 0
    closer = 0
    for found in re.finditer(r'(?<!\\)\\*"', text):
        if len(found[0]) % 2:
            closer = found.end()
    strings = text.count('"', closer)
    if language in ("javascript", "typescript"):
        closer = 0
        for found in re.finditer(r"(?<!\\)\\*`", text):
            if len(found[0]) % 2:
                closer = found.end()
        strings += text.count("`", closer)
    if language == "rust":
        ends: dict[str, int] = {}
        for found in re.finditer(r'r(#+)"', text):
            if found[1] not in ends:
                ends[found[1]] = text.rfind('"' + found[1])
            strings += found.end() > ends[found[1]]
    return comments, strings


def _long_line(line: str) -> str | None:
    """Why a long line is not read: it stays long without its strings, or reading it could take very long."""
    limit = LIMITS["braced_line_chars"]
    escaped = 0

    def emptied(found: re.Match) -> str:
        nonlocal escaped
        if found["q"] and not found["end"]:
            escaped += found[0].count("\\" + found["q"])
        return "_"

    short = len(_LITERAL.sub(emptied, line)) <= limit
    if not short or escaped > LIMITS["unclosed_strings"]:
        return f"a line over {limit} characters"
    if len(_SLASH.findall(line)) > LIMITS["long_line_slashes"]:
        return "a long line with very many slashes"
    return None


@lru_cache(maxsize=8)
def braced_code(text: str, language: str, defines) -> tuple[str, str | None]:
    """The text without comments and strings, or why its braces are not read.

    `defines` tells whether a line of that code reads as a definition.
    """
    comments, strings = _unclosed(text, language)
    if comments > LIMITS["unclosed_comments"] or strings > LIMITS["unclosed_strings"]:
        return "", "too many comments or strings that do not end"
    for line in text.split("\n"):
        if len(line) > LIMITS["braced_line_chars"] and (why := _long_line(line)):
            return "", why
    code = blank(text, language)
    lines = code.split("\n")
    # Each line is held against every definition and pair of braces found so far.
    if len(lines) * (code.count("{") + sum(defines(n, language) for n in lines)) > LIMITS["braced_work"]:
        return "", TOO_LARGE
    return code, None
