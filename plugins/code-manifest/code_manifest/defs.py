"""Where the definitions of a text file are, so that a changed region is named by a definition line only."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from .impact_names import parse_functions

_DATA = json.loads((Path(__file__).parent / "data" / "definitions.json").read_text(encoding="utf-8"))
_NOT_NAMES = set(_DATA["not_names"])
_PATTERNS = {
    language: [(kind, re.compile(pattern)) for kind, pattern in found]
    for language, found in _DATA["patterns"].items()
}
_PATTERNS["typescript"] = _PATTERNS["javascript"]
_MEMBER = re.compile(_DATA["class_member"])
# Comments and strings, so that a brace or a keyword inside one is not read as code.
_COMMENT = r"/\*.*?\*/|//[^\n]*"
_STRING = r'"(?:\\.|[^"\\\n])*"'
_CHAR = r"'(?:\\[^\n]{1,8}?|[^'\\\n])'"
_QUOTE = r"'(?:\\.|[^'\\\n])*'"
_TEMPLATE = r"`(?:\\.|[^`\\])*`"
# A template holding a template in ${...}: each part starts differently, so a miss stays quick.
_NESTING = (
    r"`(?:\\.|[^`\\$]|\$(?!\{)|\$\{(?:[^{}`\"'\\]|"
    + f"{_STRING}|{_QUOTE}|{_TEMPLATE}"
    + r"|\{[^{}`]*\})*\})*`"
)
_HIDDEN = {
    "go": (_COMMENT, _STRING, _CHAR, r"`[^`]*`"),
    "java": (_COMMENT, r'""".*?"""', _STRING, _CHAR),
    "csharp": (_COMMENT, r'""".*?"""', r'[$]?@[$]?"(?:""|[^"])*"', _STRING, _CHAR),
    "javascript": (
        _COMMENT,
        _STRING,
        _QUOTE,
        _NESTING,
        _TEMPLATE,
        r"(?<=[=(,:!&|?{;\[])[ \t]*/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n])*/",
    ),
    "rust": (_COMMENT, r'b?r(#*)".*?"\1', r'"(?:\\.|[^"\\])*"', _CHAR),
    "kotlin": (_COMMENT, r'""".*?"""', _STRING, _CHAR),
    "php": (_COMMENT, r"#[^\n\[]*", _STRING, _QUOTE),
    "shell": (r"(?<![$\w{\\])#[^\n]*", r'"(?:\\.|[^"\\])*"', r"'[^']*'"),
}
_HIDDEN["typescript"] = _HIDDEN["javascript"]


@dataclass(frozen=True)
class Definition:
    """A name, what kind of thing its line defines, and the lines from that line to the end of its body."""

    name: str
    kind: str
    line: int
    end: int


def language_of(file: str) -> str | None:
    """The language whose definition lines can be read in this file."""
    base = file.rsplit("/", 1)[-1]
    return next((d for p, d in _DATA["languages"].items() if fnmatchcase(base, p)), None)


def definitions(text: str, file: str, code: str | None = None) -> list[Definition]:
    """Every definition of a text, in line order; none when its language or its shape is not known.

    `code` is what code_only made of this text, when the caller holds it already.
    """
    if file.endswith(".py"):
        return [Definition(f["name"], "function", f["line"], f["end"]) for f in parse_functions(text, file)]
    language = language_of(file)
    if language is None:
        return []
    lines = text.splitlines()
    if language == "yaml":
        return _yaml(lines)
    if language in ("dockerfile", "markdown"):
        return _flat(lines, language)
    return _braced(code_only(text, language) if code is None else code, language)


def _flat(lines: list[str], language: str) -> list[Definition]:
    """Dockerfile stages and Markdown headings: each runs to the next one of its level."""
    heads = []
    fence = False
    for n, line in enumerate(lines, 1):
        if language == "markdown":
            if line.lstrip().startswith(("```", "~~~")):
                fence = not fence
            found = None if fence else re.match(r"(#{1,6})\s+\S", line)
            if found:
                heads.append((n, len(found[1]), line.strip()))
        elif found := re.match(r"\s*FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", line, re.IGNORECASE):
            heads.append((n, 1, "stage " + found[2] if found[2] else "FROM " + found[1]))
    out = []
    for i, (n, level, name) in enumerate(heads):
        end = next((m - 1 for m, other, _ in heads[i + 1 :] if other <= level), len(lines))
        out.append(Definition(name, "block", n, end))
    return _unshared(out)


_KEY = re.compile(r"""^(\s*)(-\s+)?("[^"]*"|'[^']*'|[^\s#'"{\[][^:#]*?)\s*:(?:\s+(.*?))?\s*$""")


def _yaml(lines: list[str]) -> list[Definition]:
    """YAML keys that open a block, and list items that give their own name."""
    opened: list[list] = []  # [indent, name, line, is a definition]
    out: list[Definition] = []
    last = 0
    literal = None

    def close(indent: int) -> None:
        while opened and opened[-1][0] >= indent:
            _, name, line, kept = opened.pop()
            if kept:
                out.append(Definition(name, "block", line, last))

    for n, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if literal is not None:
            if indent > literal:
                last = n
                continue
            literal = None
        dash = stripped == "-" or stripped.startswith("- ")
        # A list may stand at its key's own indent.
        close(indent + 1 if dash else indent)
        found = _KEY.match(line)
        if found:
            _, item, key, value = found.groups()
            key = key.strip("\"'")
            value = (value or "").split(" #")[0].strip()
            column = indent + len(item or "")
            # The nearest block's name already holds the ones above it.
            path = [name for _, name, _, kept in opened if kept and not name.startswith("step ")][-1:]
            if item:
                if key == "name" and value:
                    opened.append([indent, "step " + value.strip("\"'"), n, True])
                elif not value:
                    opened.append([column, ".".join([*path, key]), n, True])
            elif not value or value[0] in "|>&":
                opened.append([indent, ".".join([*path, key]), n, True])
            if value[:1] in ("|", ">"):
                literal = column
        last = n
    close(0)
    return _unshared(sorted(out, key=lambda d: (d.line, -d.end)))


def _unshared(found: list[Definition]) -> list[Definition]:
    """Only the names one block alone has: a shared one does not say which block is meant."""
    names = [d.name for d in found]
    return [d for d in found if names.count(d.name) == 1]


def defines(line: str, language: str) -> bool:
    """True when a line of code_only's text reads as a definition by itself."""
    return _named(line.strip(), language)[0] is not None


def code_only(text: str, language: str) -> str:
    """The text with every comment and string blanked, its lines kept where they were."""
    hidden = re.compile(
        "|".join(f"(?:{p})" for p in _renumbered(_HIDDEN[language])), re.DOTALL | re.MULTILINE
    )
    return hidden.sub(lambda m: "\n" * m[0].count("\n") or " _ ", text)


def _renumbered(patterns: tuple[str, ...]) -> list[str]:
    """Line comments stop at the line's end although the joined pattern lets a dot take any character."""
    out = []
    groups = 0
    for pattern in patterns:
        if r"\1" in pattern:
            pattern = pattern.replace(r"\1", "\\" + str(groups + 1))
        groups += re.compile(pattern).groups
        out.append(pattern)
    return out


def _braced(code: str, language: str) -> list[Definition]:
    """Definitions of a language whose bodies are held in braces."""
    lines = code.split("\n")
    opens: list[int] = []
    pairs: list[tuple[int, int]] = []  # (line of "{", line of its "}")
    for n, line in enumerate(lines, 1):
        for char in line:
            if char == "{":
                opens.append(n)
            elif char == "}":
                if not opens:
                    return []
                pairs.append((opens.pop(), n))
    if opens:
        return []  # the braces were not read as the language reads them: no name is better than a guess
    ends: dict[int, int] = {}
    for first, last in pairs:
        ends[first] = max(last, ends.get(first, 0))
    found: list[tuple[Definition, str | None]] = []
    for n, line in enumerate(lines, 1):
        stripped = line.strip()
        kind, name, of, column = _named(stripped, language)
        if kind is None and language in ("javascript", "typescript") and _in_class(found, ends, lines, n):
            member = _MEMBER.match(stripped)
            if member:
                kind, name, of = "function", member["name"] or member["other"], None
        if kind is None or name in _NOT_NAMES:
            continue
        column += len(line) - len(line.lstrip())
        found.append((Definition(name, kind, n, _end(lines, ends, n, column)), of))
    out = []
    for d, of in found:
        if of is None:
            holders = [
                h
                for h, _ in found
                if h.kind == "type" and h.line < d.line and d.end <= h.end and language not in ("go", "shell")
            ]
            of = holders[-1].name if holders else None
        out.append(Definition(f"{of}.{d.name}" if of else d.name, d.kind, d.line, d.end))
    return out


def _named(line: str, language: str) -> tuple[str | None, str | None, str | None, int]:
    """(kind, name, owner, column) that a line defines; the column is where a function given to a call starts."""
    for kind, pattern in _PATTERNS.get(language, ()):
        if found := pattern.match(line):
            groups = found.groupdict()
            column = found.start("here") if "here" in groups else 0
            return kind, found["name"], groups.get("of"), column
    return None, None, None, 0


def _in_class(found: list, ends: dict, lines: list[str], n: int) -> bool:
    """True when line n stands directly in the body of a class, not in a method or an object of it."""
    classes = [d for d, _ in found if d.kind == "type" and d.line < n <= d.end]
    if not classes:
        return False
    inner = max((first for first, last in ends.items() if first < n <= last), default=0)
    return inner == _opening(lines, classes[-1].line)


def _opening(lines: list[str], n: int, column: int = 0) -> int | None:
    """The line of the brace that opens the body of the definition on line n; None when it has none."""
    depth = 0
    for at in range(n, min(n + 12, len(lines) + 1)):
        for char in lines[at - 1][column if at == n else 0 :]:
            if char in "([":
                depth += 1
            elif char in ")]":
                depth -= 1
            elif depth <= 0 and char == "{":
                return at
            elif depth <= 0 and char == ";":
                return None
    return None


def _end(lines: list[str], ends: dict[int, int], n: int, column: int = 0) -> int:
    """The last line of the definition on line n."""
    at = _opening(lines, n, column)
    return ends.get(at, n) if at else n
