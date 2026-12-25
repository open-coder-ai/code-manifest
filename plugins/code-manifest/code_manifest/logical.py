"""The lines of a file as the machine reads them: a call or command split over lines is one line again, and
what is compared does not change with its quotes or layout."""

from __future__ import annotations

import json
import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .blanking import blank

_LIMITS = json.loads((Path(__file__).parent / "data" / "doors.json").read_text(encoding="utf-8"))["limits"]
# The language whose comments and strings are blanked before brackets are counted.
_LANGUAGES = {
    "js": "javascript", "mjs": "javascript", "cjs": "javascript", "jsx": "javascript", "vue": "javascript",
    "svelte": "javascript", "ts": "typescript", "mts": "typescript", "cts": "typescript", "tsx": "typescript",
    "go": "go", "java": "java", "scala": "java", "kt": "kotlin", "swift": "kotlin", "cs": "csharp",
    "rs": "rust", "php": "php", "rb": "php", "c": "java", "cc": "java", "cpp": "java", "h": "java",
}  # fmt: skip
_MOST_LINES, _MOST_CHARS = 40, 4000
# A line that opens a block of statements: what follows is not the rest of the call.
_BLOCK = re.compile(r"(?:=>|\)|\bfunction\b[^{]{0,80})\s{0,9}\{\s{0,9}$")
_SHELL_ON = re.compile(r"(?:(?<!\\)(?:\\\\)*\\|\|\||&&|(?<![|>])\|)\s{0,9}$")
_SHELLS = frozenset(["shell", "docker", "workflow", "settings", "config", "command", "package-json"])
_SPACE = re.compile(r"\s{0,200}([^\w\s])\s{0,200}")


def joined(text: str, kind: str, file: str = "") -> list[tuple[int, int, str]]:
    """(first line, last line, text) of every logical line."""
    lines = text.split("\n")
    if kind in _SHELLS:
        return _runs(lines, lambda n: bool(_SHELL_ON.search(lines[n][-200:])))
    language = _LANGUAGES.get(file.rsplit(".", 1)[-1].lower(), "javascript" if not file else "")
    if kind not in ("code", "html") or not language or kind == "html":
        return [(n, n, line) for n, line in enumerate(lines, 1)]
    bare = blank(text, language).split("\n")
    lines = [_unremarked(line, language) for line in lines]
    if len(bare) != len(lines):
        return [(n, n, line) for n, line in enumerate(lines, 1)]
    depth = 0

    def goes_on(n: int) -> bool:
        nonlocal depth
        code = bare[n]
        depth = max(depth + code.count("(") + code.count("[") - code.count(")") - code.count("]"), 0)
        if depth and _BLOCK.search(code[-200:]):
            depth = 0
        return depth > 0 or (n + 1 < len(bare) and bare[n + 1].lstrip().startswith("."))

    return _runs(lines, goes_on)


def _unremarked(line: str, language: str) -> str:
    """A line without the comment in it or at its end."""
    hash_too = language == "php"
    if "//" not in line and "/*" not in line and not (hash_too and "#" in line):
        return line
    quote, at, out, kept = "", 0, [], 0
    while at < len(line):
        char = line[at]
        if char == "\\":
            at += 2
            continue
        if quote:
            quote = "" if char == quote else quote
        elif char in "\"'`":
            quote = char
        elif line.startswith("/*", at):
            closed = line.find("*/", at + 2)
            out.append(line[kept:at])
            if closed < 0:
                return "".join(out)
            at = kept = closed + 2
            continue
        elif (line.startswith("//", at) and line[at - 1 : at] != ":") or (
            hash_too and char == "#" and line[at + 1 : at + 2] == " " and line[at - 1 : at] in ("", " ", "\t")
        ):
            out.append(line[kept:at])
            return "".join(out)
        at += 1
    out.append(line[kept:])
    return "".join(out)


@dataclass(frozen=True)
class _Marks:
    """What one pass over a line finds: where quotes open and close, and outside them where one command ends
    and where its output is sent away."""

    quotes: list[int]
    starts: list[int]
    ends: list[int]
    redirects: list[int]


# Asked once for each thing seen on a line, and read once for all of them.
@lru_cache(maxsize=8)
def _marks(text: str) -> _Marks:
    marks = _Marks([], [], [], [])
    quote, at = "", 0
    while at < len(text):
        char = text[at]
        if char == "\\":
            at += 2
            continue
        if quote:
            if char == quote:
                quote = ""
                marks.quotes.append(at)
        else:
            if char in ";&|`" or text.startswith("$(", at):
                marks.starts.append(at)
                marks.ends.append(at + (2 if char == "$" else 1))
            if char in "\"'`":
                quote = char
                marks.quotes.append(at)
            elif char == ">" and text[at - 1 : at] != "2":
                marks.redirects.append(at)
        at += 1
    return marks


def quoted_at(text: str, at: int) -> bool:
    """True when this place of a line stands inside quotes."""
    return bisect_left(_marks(text).quotes, at) % 2 == 1


_PRINTS = re.compile(
    r"^\s{0,40}(?:(?:RUN|then|else|do|run:|-)\s{1,9}|\{\s{0,9})?(?:echo|printf|die|warn|Write-Host)\s"
)


def only_printed(text: str, at: int) -> bool:
    """True when the command around this place only shows it: an echo that goes to no file or program."""
    marks = _marks(text)
    before = bisect_right(marks.ends, at)
    start = marks.ends[before - 1] if before else 0
    after = bisect_left(marks.starts, at)
    stop = marks.starts[after] if after < len(marks.starts) else len(text)
    command = text[start:stop]
    if not _PRINTS.search(command) or "$(" in command or "`" in command:
        return False
    if text[stop : stop + 1] == "|" and text[stop : stop + 2] != "||":
        return False
    sent = bisect_left(marks.redirects, start)
    return not (sent < len(marks.redirects) and marks.redirects[sent] < stop)


def chunks(line: str):
    """A line in pieces short enough that no pattern takes long on it, each with where it starts."""
    size, step = _LIMITS["line_chars"], _LIMITS["line_chars"] - _LIMITS["overlap"]
    if len(line) <= size:
        yield 0, line
        return
    for start in range(0, len(line), step):
        yield start, line[start : start + size]


def _runs(lines: list[str], goes_on) -> list[tuple[int, int, str]]:
    out: list[tuple[int, int, str]] = []
    first, parts, size = 0, [], 0
    for n, line in enumerate(lines):
        on = goes_on(n)
        part = line.strip() if parts else line.rstrip()
        if on and part.endswith("\\"):
            part = part[:-1].rstrip()
        parts.append(part)
        size += len(part)
        if on and n + 1 < len(lines) and len(parts) < _MOST_LINES and size < _MOST_CHARS:
            continue
        out.append((first + 1, n + 1, " ".join(parts)))
        first, parts, size = n + 1, [], 0
    return out


def call_from(text: str, start: int, end: int) -> str:
    """The match; for one that runs past its call's closing bracket, the call and no more."""
    opened = text.find("(", start, end)
    if opened < 0:
        return text[start:end]
    depth, quote, at = 0, "", opened
    while at < end:
        char = text[at]
        if quote:
            if char == "\\":
                at += 1
            elif char == quote:
                quote = ""
        elif char in "\"'`":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if not depth:
                return text[start : at + 1]
        at += 1
    return text[start:end]


def plain(text: str) -> str:
    """A thing as it is compared: one kind of quote, no layout."""
    text = text.replace('"', "'").replace("`", "'")
    text = " ".join(_SPACE.sub(r"\1", text).split())
    return re.sub(r",(?=[)\]}])", "", text).rstrip(",;")
