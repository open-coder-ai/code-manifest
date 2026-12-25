"""The safety lines a file holds, so that one taken out can be said. Python is read by its syntax tree."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from .logical import chunks, joined, only_printed
from .pyparse import parse

_DATA = json.loads((Path(__file__).parent / "data" / "guards.json").read_text(encoding="utf-8"))
SAYS: dict[str, str] = _DATA["says"]
_LINES = [(g["name"], g["kinds"], re.compile(g["pattern"])) for g in _DATA["lines"]]
_REMARKS = ("#", "//", "/*", "* ", "<!--", "REM ", "::")


def guards(text: str, kind: str | None, file: str) -> list[tuple[str, int]]:
    """(which check, line) of every safety line of a file."""
    if kind == "python":
        try:
            return _python(parse(text))
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return []
    signs = [(name, pattern) for name, kinds, pattern in _LINES if kind in kinds]
    out = []
    for first, _, line in joined(text, kind or "", file) if signs else ():
        if line.lstrip().startswith(_REMARKS):
            continue
        taken = set()
        # The same pieces the signals read, so that a very long line costs no more here.
        for offset, part in chunks(line):
            for number, (name, pattern) in enumerate(signs):
                for found in pattern.finditer(part):
                    at = offset + found.start()
                    # A pattern tied to the start of a line does not hold at the start of a later piece.
                    if (number, at) in taken or (offset and pattern.pattern.startswith("^")):
                        continue
                    taken.add((number, at))
                    if kind == "docker" or not only_printed(part, found.start()):
                        out.append((name, first))
    return out


def _python(tree: ast.AST) -> list[tuple[str, int]]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            last = _last(node.func)
            if last in _DATA["python_calls"]:
                out.append((_DATA["python_calls"][last], node.lineno))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for decorator in node.decorator_list:
                last = _last(decorator.func if isinstance(decorator, ast.Call) else decorator)
                if last in _DATA["python_decorators"]:
                    out.append((_DATA["python_decorators"][last], decorator.lineno))
    return out


def _last(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    return node.attr if isinstance(node, ast.Attribute) else ""
