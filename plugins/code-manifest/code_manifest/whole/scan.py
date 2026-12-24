"""Every file a commit keeps, put in exactly one list, with the functions of the code to explain."""

from __future__ import annotations

import ast
import json
import re
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path

from ..defs import code_only, definitions, language_of
from ..folders import shown
from ..ids import git_command
from .doors import doors
from .settings import RULES, WholeError, message
from .special import special_cases

LIMITS = RULES["limits"]
_SKIP = json.loads((Path(__file__).parent.parent / "data" / "skip_files.json").read_text(encoding="utf-8"))
_SHEBANGS = [(re.compile(pattern), language) for pattern, language in RULES["shebangs"]]


@dataclass(frozen=True)
class Function:
    """One function: where it is, and the functions inside it, which are not counted as its own text."""

    file: str
    name: str
    line: int
    end: int
    holes: tuple[tuple[int, int], ...] = ()

    def own_lines(self) -> list[int]:
        """Its line numbers, each function inside it standing as its first line only."""
        skipped = {n for first, last in self.holes for n in range(first + 1, last + 1)}
        return [n for n in range(self.line, self.end + 1) if n not in skipped]


@dataclass
class File:
    """A code file in scope."""

    name: str
    oid: str
    language: str
    lines: int = 0
    functions: list[Function] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    doors: list[tuple[str, int]] = field(default_factory=list)
    # By a function's (first, last) line; None where special cases are not counted.
    special: dict | None = None


@dataclass
class Scan:
    """The lists of a commit: every file is in exactly one of them."""

    commit: str
    explained: list[File] = field(default_factory=list)
    no_function: list[File] = field(default_factory=list)
    set_aside: list[tuple[str, str, int]] = field(default_factory=list)  # (file, why, functions seen)
    unknown: list[str] = field(default_factory=list)
    unreadable: list[tuple[str, str]] = field(default_factory=list)

    def code(self) -> list[File]:
        """The files that are grouped into parts."""
        return sorted(self.explained + self.no_function, key=lambda f: f.name)


def run_git(repo: str, what: str, *args: str) -> bytes:
    """What a git command prints, as bytes."""
    cmd, env = git_command(repo, *args)
    done = subprocess.run(cmd, capture_output=True, env=env, check=False)
    if done.returncode:
        raise WholeError(message("git_failed", what=what))
    return done.stdout


class Blobs:
    """File contents read by id through one git process."""

    def __init__(self, repo: str):
        cmd, env = git_command(repo, "cat-file", "--batch")
        self.proc = subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def __enter__(self):
        return self

    def __exit__(self, *_: object) -> None:
        self.proc.stdin.close()
        self.proc.stdout.close()
        self.proc.wait()

    def read(self, oid: str) -> bytes | None:
        """The content of one blob; None when the clone does not hold it."""
        self.proc.stdin.write(oid.encode("ascii") + b"\n")
        self.proc.stdin.flush()
        head = self.proc.stdout.readline().split()
        if len(head) != 3:
            if head[-1:] != [b"missing"]:
                raise WholeError(message("git_failed", what="read a file"))
            return None
        size = int(head[2])
        data = self.proc.stdout.read(size + 1)
        if len(data) != size + 1:
            raise WholeError(message("git_failed", what="read a file"))
        return data[:-1]


def tree(repo: str, commit: str) -> Iterator[tuple[str, str, int, str]]:
    """(mode, id, size, path) of every entry the commit keeps."""
    out = run_git(repo, "list the files", "ls-tree", "-r", "-z", "--full-tree", "-l", commit)
    for row in out.split(b"\0"):
        if not row:
            continue
        head, path = row.split(b"\t", 1)
        mode, _, oid, size = head.split()
        name = path.decode("utf-8", "surrogateescape")
        yield mode.decode(), oid.decode(), int(size) if size.isdigit() else 0, name


def decoded(data: bytes) -> str:
    """A file's text with one kind of line end, so that every system counts the same lines."""
    return data.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")


def aside_reason(name: str) -> str | None:
    """Why a file is set aside for where it lies or what it is called; None to read it."""
    *folders, base = name.split("/")
    for folder in folders:
        if folder in RULES["aside_folders"]:
            return RULES["aside_folders"][folder]
        if folder.startswith("."):
            return RULES["dot_folder"]
    for pattern, why in RULES["aside_files"].items():
        if fnmatchcase(base, pattern):
            return why
    if any(fnmatchcase(name, p) or fnmatchcase(name, "*/" + p) for p in _SKIP["patterns"]):
        return "generated or vendored"
    return None


def _language(name: str) -> str | None:
    """The language a file's name says."""
    return "python" if name.endswith(".py") else language_of(name)


def _shebang(data: bytes) -> str | None:
    """The language the first line of a script names."""
    if not data.startswith(b"#!"):
        return None
    first = data.split(b"\n", 1)[0][:200].decode("utf-8", "replace")
    return next((language for pattern, language in _SHEBANGS if pattern.search(first)), None)


def _unclosed(text: str, language: str) -> tuple[int, int]:
    """(comments, strings): how many openings have no end after them.

    Each one makes the reader of braces look through the rest of the file, so many of them take very long.
    """
    comments = text[text.rfind("*/") + 1 :].count("/*") if language != "shell" else 0
    closer = 0
    for found in re.finditer(r'(?<!\\)\\*"', text):
        if len(found[0]) % 2:
            closer = found.end()
    strings = text.count('"', closer)
    if language == "rust":
        ends: dict[str, int] = {}
        for found in re.finditer(r'r(#+)"', text):
            end = ends.setdefault(found[1], text.rfind('"' + found[1]))
            strings += found.end() > end
    return comments, strings


def _too_hard(text: str, language: str) -> str | None:
    """Why the braces of a text are not read: reading it could take very long."""
    lines = text.split("\n")
    if len(lines) > LIMITS["braced_lines"]:
        return f"over {LIMITS['braced_lines']} lines"
    if max(map(len, lines)) > LIMITS["braced_line_chars"]:
        return f"a line over {LIMITS['braced_line_chars']} characters"
    if len(lines) * (text.count("{") + 1) > LIMITS["braced_work"]:
        return "too many braces and lines together"
    comments, strings = _unclosed(text, language)
    if comments > LIMITS["unclosed_comments"] or strings > LIMITS["unclosed_strings"]:
        return "too many comments or strings that do not end"
    return None


def _braces_pair(text: str, language: str) -> bool:
    """False when the braces outside comments and strings do not pair up."""
    depth = 0
    for char in re.findall(r"[{}]", code_only(text, language)):
        depth += 1 if char == "{" else -1
        if depth < 0:
            return False
    return depth == 0


def read_functions(text: str, name: str, language: str) -> tuple[list[Function], str | None]:
    """The functions of a text, and why it cannot be read when it cannot."""
    if language != "python" and (why := _too_hard(text, language)):
        return [], why
    suffix = RULES["suffix"].get(language)
    as_file = name + suffix if suffix and _language(name) != language else name
    try:
        found = sorted(
            (d for d in definitions(text, as_file) if d.kind == "function"), key=lambda d: (d.line, -d.end)
        )
        if not found:
            if language == "python":
                ast.parse(text)
            elif not _braces_pair(text, language) and language != "shell":
                return [], "its braces do not pair up"
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return [], "it cannot be read as " + language
    out = []
    for i, d in enumerate(found):
        holes: list[tuple[int, int]] = []
        for at in range(i + 1, len(found)):
            inner = found[at]
            if inner.line > d.end:
                break
            if inner.line > d.line and inner.end <= d.end and (not holes or inner.line > holes[-1][1]):
                holes.append((inner.line, inner.end))
        out.append(Function(name, d.name, d.line, d.end, tuple(holes)))
    return out, None


def python_imports(text: str, name: str) -> list[str]:
    """The module names a Python file imports, a dotted-relative one written from the root."""
    try:
        nodes = list(ast.walk(ast.parse(text)))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []
    here = name[:-3].split("/")
    out = []
    for node in nodes:
        if isinstance(node, ast.Import):
            out += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = ".".join(here[: -node.level] + ([base] if base else []))
            out += [f"{base}.{alias.name}" for alias in node.names] + [base]
    return out


def scan(repo: str, commit: str) -> Scan:
    """Sort every file of a commit into its list; contents come from git, never from the work folder."""
    result = Scan(commit)
    entries = sorted(tree(repo, commit), key=lambda e: e[3])
    if len(entries) > LIMITS["files"]:
        raise WholeError(message("too_many", most=LIMITS["files"]))
    with Blobs(repo) as blobs:
        for mode, oid, size, raw in entries:
            _sort(result, blobs, mode, oid, size, raw)
    return result


def _sort(result: Scan, blobs: Blobs, mode: str, oid: str, size: int, raw: str) -> None:
    """Put one entry of the tree into its list."""
    name = shown(raw)
    if mode == "160000":
        result.set_aside.append((name, "submodule", 0))
        return
    if mode == "120000":
        result.set_aside.append((name, "link", 0))
        return
    why = aside_reason(name)
    language = _language(name)
    if language in RULES["not_code"]:
        result.set_aside.append((name, why or "settings and text", 0))
        return
    bare = language is None and "." not in name.rsplit("/", 1)[-1]
    if language is None and not bare:
        result.set_aside.append((name, why, 0)) if why else result.unknown.append(name)
        return
    if size > LIMITS["file_bytes"]:
        result.set_aside.append((name, why or f"over {LIMITS['file_bytes']} bytes", 0))
        return
    data = blobs.read(oid)
    if data is not None:
        language = language or _shebang(data)
    if language is None:
        result.set_aside.append((name, why, 0)) if why else result.unknown.append(name)
        return
    broken = "git does not hold its content here" if data is None else "it holds binary data"
    if data is None or b"\0" in data:
        result.set_aside.append((name, why, 0)) if why else result.unreadable.append((name, broken))
        return
    text = decoded(data)
    functions, unread = read_functions(text, name, language)
    if why:
        result.set_aside.append((name, why, len(functions)))
        return
    if unread:
        result.unreadable.append((name, unread))
        return
    found = File(name, oid, language, len(text.removesuffix("\n").split("\n")), functions)
    found.doors = doors(text, language)
    if language == "python":
        found.imports = python_imports(text, name)
        found.special = special_cases(text)
    (result.explained if functions else result.no_function).append(found)
