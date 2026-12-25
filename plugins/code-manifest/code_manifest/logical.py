"""The lines of a file as the machine reads them: a call or command split over lines is one line again, and
what is compared does not change with its quotes or layout."""

from __future__ import annotations

import re

from .blanking import blank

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
