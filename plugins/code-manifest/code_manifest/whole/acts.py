"""Where a file starts another program, and where it writes or removes files: facts of the program.

Python by the syntax tree; other languages by calls outside strings and comments. A language not listed in
data/whole_acts.json is not read for this, and the page says so.
"""

from __future__ import annotations

import ast
import re

from ..pyparse import parse
from .settings import ACTS

_PATTERNS = {
    language: (
        {kind: re.compile(p) for kind, p in found["needs"].items()},
        {kind: [re.compile(p) for p in found[kind]] for kind in ("starts", "writes")},
    )
    for language, found in ACTS["patterns"].items()
}
_SHELL = re.compile(ACTS["shell"]["writes"])
_SHELL_SPLIT = re.compile(r"&&|\|\||[;|]")
_SHELL_WORD = re.compile(r"[A-Za-z_./][\w./-]*")


def acts(text: str, code: str, language: str) -> set[tuple[str, int]] | None:
    """(kind, line) for each place; None when this language is not read for it."""
    if language == "python":
        return _python(text)
    if language == "shell":
        return _shell(code or text)
    found = _PATTERNS.get(ACTS["same_as"].get(language, language))
    if found is None:
        return None
    needs, patterns = found
    out = set()
    lines = (code or text).split("\n")
    for kind, wanted in patterns.items():
        if kind in needs and not needs[kind].search(text):
            continue
        out |= {(kind, n) for n, line in enumerate(lines, 1) if any(p.search(line) for p in wanted)}
    if typed := ACTS["patterns"].get(ACTS["same_as"].get(language, language), {}).get("typed_writes"):
        out |= _typed(lines, typed)
    return out


def _typed(lines: list[str], typed: dict) -> set[tuple[str, int]]:
    """Calls on a name the file declares as of this type: only then does the text show what is removed."""
    declared = re.compile(rf"(?<![\w.]){typed['type']}\s+(\w+)\s*(?=[=;:),])")
    names = {name for line in lines for name in declared.findall(line)}
    if not names:
        return set()
    called = re.compile(rf"(?<![\w.])(?:this\.)?(\w+)\s*\.\s*(?:{typed['calls']})\s*\(\s*\)")
    return {("writes", n) for n, line in enumerate(lines, 1) if names.intersection(called.findall(line))}


def _shell(code: str) -> set[tuple[str, int]]:
    """A shell's lines that run a program that is not its own word, and those that write or remove."""
    own = set(re.findall(r"^\s*(?:function\s+)?([\w-]+)\s*\(\)", code, re.MULTILINE))
    out = set()
    for n, line in enumerate(code.split("\n"), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if _SHELL.search(line):
            out.add(("writes", n))
        for piece in _SHELL_SPLIT.split(line):
            word = piece.split()[0] if piece.split() else ""
            if _SHELL_WORD.fullmatch(word) and word not in own and word not in ACTS["shell"]["not_programs"]:
                out.add(("starts", n))
    return out


def _dotted(node: ast.expr, names: dict[str, str]) -> str:
    """The full name a called expression stands for, as far as the imports say."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute) and len(parts) < 8:
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    return ".".join([names.get(node.id, node.id), *reversed(parts)])


def _writing_mode(node: ast.Call, name: str) -> bool:
    """True when an open call's mode says it writes."""
    at = 0 if name == "" else 1
    mode = node.args[at] if len(node.args) > at else None
    mode = next((k.value for k in node.keywords if k.arg == "mode"), mode)
    return (
        isinstance(mode, ast.Constant) and isinstance(mode.value, str) and bool(set(mode.value) & set("wax+"))
    )


def _python(text: str) -> set[tuple[str, int]] | None:
    """The calls of a Python file that start a program, or write or remove."""
    try:
        nodes = list(ast.walk(parse(text)))
    except SyntaxError:
        return None
    names: dict[str, str] = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            names |= {a.asname: a.name for a in node.names if a.asname}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names |= {a.asname or a.name: f"{node.module}.{a.name}" for a in node.names}
    known = ACTS["python"]
    out = set()
    for node in nodes:
        if not isinstance(node, ast.Call):
            continue
        name = _dotted(node.func, names)
        method = node.func.attr if isinstance(node.func, ast.Attribute) else ""
        if name in known["starts"]:
            out.add(("starts", node.lineno))
        elif (
            name in known["writes"]
            or method in known["write_methods"]
            or (name in known["open_calls"] and _writing_mode(node, name))
            or (method == "open" and name not in known["open_calls"] and _writing_mode(node, ""))
        ):
            out.add(("writes", node.lineno))
    return out
