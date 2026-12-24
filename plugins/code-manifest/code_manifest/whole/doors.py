"""The doors of one whole file: (id, line) pairs seen by the program.

A stand-in with few signals. The shared door signals replace `doors` behind the same interface.
"""

from __future__ import annotations

import ast
import re

from .settings import DOORS

_CALLS = {name: door for door, names in DOORS["python_calls"].items() for name in names}
_PATTERNS = {
    language: [(door, re.compile(pattern)) for door, pattern in found]
    for language, found in DOORS["patterns"].items()
}
_PATTERNS["typescript"] = _PATTERNS["javascript"]


def doors(text: str, language: str) -> list[tuple[str, int]]:
    """Every door of a text, in line order."""
    found = _python(text) if language == "python" else _lines(text, _PATTERNS.get(language, []))
    return sorted(found, key=lambda pair: (pair[1], pair[0]))


def _lines(text: str, patterns: list) -> set[tuple[str, int]]:
    """Signals read line by line; a very long line is read only at its start."""
    limit = DOORS["line_chars"]
    return {
        (door, n)
        for n, line in enumerate(text.split("\n"), 1)
        for door, pattern in patterns
        if pattern.search(line[:limit])
    }


def _dotted(node: ast.expr) -> str:
    """The name a call is written with, as far as it is a plain chain of names."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    parts.append(node.id if isinstance(node, ast.Name) else "?")
    return ".".join(reversed(parts))


def _writes(node: ast.Call) -> bool:
    """True when a call of open names a mode that writes."""
    given = [*node.args[1:2], *(k.value for k in node.keywords if k.arg == "mode")]
    return any(
        isinstance(a, ast.Constant) and isinstance(a.value, str) and set("wax+") & set(a.value) for a in given
    )


def _python(text: str) -> set[tuple[str, int]]:
    """Signals of a Python file by its syntax tree; none when it cannot be read."""
    try:
        nodes = list(ast.walk(ast.parse(text)))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return set()
    found = set()
    for node in nodes:
        if not isinstance(node, ast.Call):
            continue
        name = _dotted(node.func)
        last = name.rsplit(".", 1)[-1]
        door = _CALLS.get(name) or (_CALLS.get(last) if "." in name else None)
        if last == "open" and _writes(node):
            door = "writes-files"
        if door:
            found.add((door, node.lineno))
    return found
