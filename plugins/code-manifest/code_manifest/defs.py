"""Where the definitions of a text file are, so that a changed region is named by a definition line only."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from .blanking import blank
from .holders import Holders
from .impact_names import parse_functions
from .pyparse import too_chained
from .readable import braced_code

_DATA = json.loads((Path(__file__).parent / "data" / "definitions.json").read_text(encoding="utf-8"))
_NOT_NAMES = set(_DATA["not_names"])
_PATTERNS = {
    language: [(kind, re.compile(pattern)) for kind, pattern in found]
    for language, found in _DATA["patterns"].items()
}
_PATTERNS["typescript"] = _PATTERNS["javascript"]
_MEMBER = re.compile(_DATA["class_member"])
_BRACES = re.compile(r"[{}]")
_MARKS = re.compile(r"[(\[)\]{;]")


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
    if code is None:
        code, why = braced_code(text, language, defines)
        if why:
            return []
    return _braced(code, language)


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
    later: list[tuple[int, int]] = []  # (line, level) of heads that can still end an earlier one
    for n, level, name in reversed(heads):
        while later and later[-1][1] > level:
            later.pop()
        out.append(Definition(name, "block", n, later[-1][0] - 1 if later else len(lines)))
        later.append((n, level))
    return _unshared(out[::-1])


# Read on a line without spaces at its end; a key that is not quoted keeps those before its colon.
_KEY = re.compile(r"""^(\s*)(-\s+)?((?:"[^"]*"|'[^']*')\s*|[^\s#'"{\[][^:#]*):(?:\s+(.*))?$""")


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
        found = _KEY.match(line.rstrip())
        if found:
            _, item, key, value = found.groups()
            key = key.rstrip().strip("\"'")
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
    names = Counter(d.name for d in found)
    return [d for d in found if names[d.name] == 1]


def defines(line: str, language: str) -> bool:
    """True when a line of code_only's text reads as a definition by itself."""
    return _named(line.strip(), language)[0] is not None


def code_only(text: str, language: str) -> str:
    """The text with every comment and string blanked, its lines kept where they were."""
    return blank(text, language)


def braced(language: str | None) -> bool:
    """True for a language whose bodies are held in braces."""
    return language is not None and language not in ("yaml", "dockerfile", "markdown")


def unread(text: str, file: str) -> str | None:
    """Why the definitions of a text are not read, when a limit keeps them from being read."""
    if file.endswith(".py"):
        return "it chains too many operators to be read" if too_chained(text) else None
    language = language_of(file)
    return braced_code(text, language, defines)[1] if braced(language) else None


def _braced(code: str, language: str) -> list[Definition]:
    """Definitions of a language whose bodies are held in braces."""
    lines = code.split("\n")
    opens: list[int] = []
    ends: dict[int, int] = {}  # by the line of a "{", the last line of the "}" that closes one of them
    for n, line in enumerate(lines, 1):
        for char in _BRACES.findall(line):
            if char == "{":
                opens.append(n)
            elif not opens:
                return []
            else:
                first = opens.pop()
                ends[first] = max(n, ends.get(first, 0))
    if opens:
        return []  # the braces were not read as the language reads them: no name is better than a guess
    found: list[tuple[Definition, str | None]] = []
    bodies = _Bodies(lines, ends)
    for n, line in enumerate(lines, 1):
        stripped = line.strip()
        kind, name, of, column = _named(stripped, language)
        if kind is None and language in ("javascript", "typescript") and bodies.of_class(n):
            member = _MEMBER.match(stripped)
            if member:
                kind, name, of = "function", member["name"] or member["other"], None
        if kind is None or name in _NOT_NAMES:
            continue
        column += len(line) - len(line.lstrip())
        definition = Definition(name, kind, n, _end(lines, ends, n, column))
        found.append((definition, of))
        bodies.add(definition)
    out = []
    types = Holders()
    for d, of in found:
        if of is None and language not in ("go", "shell"):
            holder = types.reaching(d.end)
            of = holder.name if holder else None
        if d.kind == "type":
            types.add(d)
        out.append(Definition(f"{of}.{d.name}" if of else d.name, d.kind, d.line, d.end))
    return out


class _Bodies:
    """Whether a line stands directly in the body of a class, not in a method or an object of it.

    Lines are asked about in order, so the braces and classes still open are kept as they come.
    """

    def __init__(self, lines: list[str], ends: dict[int, int]):
        self.lines, self.ends = lines, ends
        self.braces: list[tuple[int, int]] = []
        self.classes: list[tuple[Definition, int | None]] = []
        self.waiting: list[Definition] = []  # met, but asked about only from the next line on
        self.line = 1

    def add(self, definition: Definition) -> None:
        if definition.kind == "type":
            self.waiting.append(definition)

    def of_class(self, n: int) -> bool:
        while self.line < n:
            if self.line in self.ends:
                self.braces.append((self.line, self.ends[self.line]))
            self.line += 1
        for definition in self.waiting:
            self.classes.append((definition, _opening(self.lines, definition.line)))
        self.waiting.clear()
        while self.classes and self.classes[-1][0].end < n:
            self.classes.pop()
        while self.braces and self.braces[-1][1] < n:
            self.braces.pop()
        if not self.classes:
            return False
        return (self.braces[-1][0] if self.braces else 0) == self.classes[-1][1]


def _named(line: str, language: str) -> tuple[str | None, str | None, str | None, int]:
    """(kind, name, owner, column) that a line defines; the column is where a function given to a call starts."""
    for kind, pattern in _PATTERNS.get(language, ()):
        if found := pattern.match(line):
            groups = found.groupdict()
            column = found.start("here") if "here" in groups else 0
            return kind, found["name"], groups.get("of"), column
    return None, None, None, 0


def _opening(lines: list[str], n: int, column: int = 0) -> int | None:
    """The line of the brace that opens the body of the definition on line n; None when it has none."""
    depth = 0
    for at in range(n, min(n + 12, len(lines) + 1)):
        for found in _MARKS.finditer(lines[at - 1], column if at == n else 0):
            char = found[0]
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
