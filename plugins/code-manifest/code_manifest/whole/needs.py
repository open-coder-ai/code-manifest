"""The packages the program itself needs, from its manifests; tools for building and tests are not among them.

A requirements file counts only where no manifest beside it says what is needed, and only the one named
requirements.txt: the others are pinned lists or lists for tools.
"""

from __future__ import annotations

import ast
import json
import posixpath
import re

from ..pyparse import parse
from .settings import RULES

_NAME = re.compile(r"[A-Za-z0-9@][\w./@:-]*")
# A dependency written out whole: a configuration word and one quoted group:name, with or without a version.
_GRADLE_LINE = re.compile(
    r"""(\w+)(?:\s*\(\s*|\s+)(["'])([\w.-]+:[\w.-]+)(?::[\w.+-]+){0,2}(?:@\w+)?\2(?:\s*\))?(?:\s*;)?(?:\s*\{.*)?"""
)
# A quoted text, which may hold what looks like a comment, or a comment to its end. One pass reads them.
_GRADLE_COMMENT = re.compile(r""""(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?|//[^\n]*|/\*""")
# The same with a version that is computed: group and name are still written out.
_GRADLE_VERSION = re.compile(
    r"""(\w+)(?:\s*\(\s*|\s+)(?:"([\w.-]+:[\w.-]+):(?=[^"]{0,300}\$)[^"]{0,300}"|(["'])([\w.-]+:[\w.-]+):\3\s*\+\s*[\w.]{1,200})"""
    r"""(?:\s*\))?(?:\s*;)?(?:\s*\{.*)?"""
)
_GRADLE_BLOCK = re.compile(r"\bdependencies\s*\{")
_GRADLE = ("build.gradle", "build.gradle.kts")
# What the program needs to run; tools for building and tests are under other words.
_RUNS = frozenset(("implementation", "api", "runtimeOnly", "compile", "runtime"))
_SECTION = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*(?:#.*)?$")
_PINNED = "requirements.txt"


def manifest(name: str) -> bool:
    """True for a file that may say which packages are needed, read here or not."""
    return posixpath.basename(name) in RULES["manifests"]["read"] + RULES["manifests"]["not_read"]


def read_by_us(name: str) -> bool:
    """True when this kind of manifest is read."""
    return posixpath.basename(name) in RULES["manifests"]["read"]


def _without_comments(text: str) -> str:
    """The text with its comments emptied, each line keeping its number."""
    out, done = [], 0
    while found := _GRADLE_COMMENT.search(text, done):
        out.append(text[done : found.start()])
        done = found.end()
        if found[0] == "/*":
            end = text.find("*/", done)
            end = len(text) if end < 0 else end + 2
            out.append("\n" * text.count("\n", done, end))
            done = end
        elif not found[0].startswith("//"):
            out.append(found[0])
    return "".join([*out, text[done:]])


def gradle(text: str) -> tuple[list[str], list[tuple[str, int]], bool]:
    """(needed, every (name, line), whether a line of a dependencies block could not be read)."""
    text = _without_comments(text)
    needed_here, named, unread, depth = [], [], False, 0
    for number, line in enumerate(text.split("\n"), 1):
        line = line.strip()
        if not depth:
            if not (opening := _GRADLE_BLOCK.search(line)):
                continue
            line, depth = line[opening.end() :].strip(), 1
        was = depth
        depth += line.count("{") - line.count("}")
        said = line[:-1].strip() if depth <= 0 and line.endswith("}") else line
        depth = max(depth, 0)
        if was != 1 or said in ("", "}"):
            continue
        if found := _GRADLE_LINE.fullmatch(said):
            word, name = found[1], found[3]
        elif found := _GRADLE_VERSION.fullmatch(said):
            word, name = found[1], found[2] or found[4]
        else:
            unread = True
            continue
        named.append((name, number))
        needed_here += [name] if word in _RUNS else []
    return needed_here, named, unread


def needs(text: str, name: str) -> list[str]:
    """The names a manifest says the program needs to run."""
    base = posixpath.basename(name)
    found = _READERS[base](text)
    return sorted({n for n in found if _NAME.fullmatch(n)})


def needed(manifests: dict[str, list[str]]) -> set[str]:
    """All names needed, leaving out a pinned list where another manifest of its folder speaks."""
    spoken = {posixpath.dirname(f) for f in manifests if posixpath.basename(f) != _PINNED}
    return {
        n
        for f, names in manifests.items()
        if posixpath.basename(f) != _PINNED or posixpath.dirname(f) not in spoken
        for n in names
    }


def _sections(text: str):
    """(section, line) of a TOML text."""
    section = ""
    for line in text.split("\n"):
        if found := _SECTION.match(line):
            section = found[1].replace('"', "")
        else:
            yield section, line


def _requirement(text: str) -> str:
    found = re.match(r"\s*([A-Za-z0-9][\w.-]*)", text)
    return found[1].lower() if found else ""


def _array(lines: list[str]) -> list[str]:
    """The strings of a TOML array that starts on the first line."""
    collected = ""
    for line in lines:
        collected += re.sub(r"""^((?:[^"'#]|"[^"]*"|'[^']*')*)#.*""", r"\1", line) + " "
        bare = re.sub(r""""[^"]*"|'[^']*'""", "", collected)
        if bare.count("[") and bare.count("[") <= bare.count("]"):
            break
    try:
        found = ast.literal_eval(parse(collected[collected.index("[") : collected.rindex("]") + 1], "eval"))
    except (ValueError, SyntaxError, RecursionError, MemoryError):
        return []
    return [x for x in found if isinstance(x, str)]


def _pyproject(text: str) -> list[str]:
    rows = list(_sections(text))
    out = []
    for i, (section, line) in enumerate(rows):
        if section == "project" and re.match(r"\s*dependencies\s*=", line):
            out += map(_requirement, _array([line, *(later for s, later in rows[i + 1 :] if s == section)]))
        elif section == "tool.poetry.dependencies" and (key := re.match(r"\s*([\w.-]+)\s*=", line)):
            out += [key[1].lower()] if key[1] != "python" else []
    return out


def _package_json(text: str) -> list[str]:
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return []
    if not isinstance(data, dict):
        return []
    parts = ("dependencies", "optionalDependencies", "peerDependencies")
    return [n for p in parts if isinstance(data.get(p), dict) for n in data[p]]


def _go_mod(text: str) -> list[str]:
    out, block = [], False
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith("require ("):
            block = True
        elif block and line == ")":
            block = False
        elif (block or line.startswith("require ")) and "// indirect" not in line:
            words = line.removeprefix("require ").split()
            out += words[:1]
    return out


def _cargo(text: str) -> list[str]:
    out = []
    for section, line in _sections(text):
        if section == "dependencies" or re.fullmatch(r"target\..*\.dependencies", section):
            if key := re.match(r"\s*([\w-]+)\s*[=.]", line):
                out.append(key[1])
        elif found := re.fullmatch(r"(?:target\..*\.)?dependencies\.([\w-]+)", section):
            out.append(found[1])
    return out


def _gemfile(text: str) -> list[str]:
    out, skipping = [], 0
    for line in text.split("\n"):
        line = line.strip()
        if re.match(r"group\b.*:(?:test|development)\b.*\bdo$", line):
            skipping = 1
        elif skipping and re.search(r"\bdo$", line):
            skipping += 1
        elif skipping and line == "end":
            skipping -= 1
        elif not skipping and (found := re.match(r"""gem\s+["']([\w.-]+)["']""", line)):
            out.append(found[1])
    return out


def _requirements(text: str) -> list[str]:
    return [_requirement(line) for line in text.split("\n") if not line.lstrip().startswith(("#", "-"))]


_READERS = {
    "pyproject.toml": _pyproject,
    "package.json": _package_json,
    "go.mod": _go_mod,
    "Cargo.toml": _cargo,
    "Gemfile": _gemfile,
    _PINNED: _requirements,
    **{name: lambda text: gradle(text)[0] for name in _GRADLE},
}
