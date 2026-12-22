"""Settings files: what their lines can prove, and which changed keys a reader must not miss."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from fnmatch import fnmatchcase
from pathlib import Path

_DATA = json.loads((Path(__file__).parent / "data" / "settings.json").read_text(encoding="utf-8"))
BLOCKS = frozenset(_DATA["blocks"])
LINES = _DATA["lines"]
_RANK = {key: (n, group["kind"]) for n, group in enumerate(_DATA["keys"]) for key in group["keys"]}
_KEY = re.compile(r"""^(\s*(?:-\s+)?)["']?([\w.-]+)["']?\s*[:=](?=\s|$)\s*(.*)$""")


def is_settings(file: str) -> bool:
    """True when a file holds settings and no functions: a line of it does not say alone what happens."""
    return any(fnmatchcase(file.rsplit("/", 1)[-1], pattern) for pattern in _DATA["files"])


def proves_little(file: str) -> bool:
    """True when a line of the file that still stands does not show that what it said still holds."""
    return is_settings(file) or any(fnmatchcase(file.rsplit("/", 1)[-1], p) for p in _DATA["prose"])


def holds_jobs(file: str) -> bool:
    """True when the file's top-level actors are jobs, whose names may read as something else."""
    return any(fnmatchcase(file, pattern) for pattern in _DATA["job_files"])


def bare(line: str) -> str:
    """A line without its indent and end comment; empty for a comment."""
    line = line.strip()
    return "" if line.startswith("#") else line.split(" #")[0].rstrip()


def _keys_above(lines: list[str], n: int, column: int) -> Iterator[str]:
    """The keys of the blocks that hold line n, nearest first, read from the indents."""
    for line in reversed(lines[: n - 1]):
        found = _KEY.match(line)
        if found and len(found[1]) < column and bare(line):
            column = len(found[1])
            yield found[2]


def ranked_key(lines: list[str], n: int) -> tuple[int, str, str, str] | None:
    """(rank, kind, key, value) when line n (from 1) sets a listed key, or stands in the block of one.

    The line that only opens such a block gives None: it says nothing by itself.
    """
    line = bare(lines[n - 1])
    if not line:
        return None
    found = _KEY.match(lines[n - 1])
    column = len(found[1]) if found else len(lines[n - 1]) - len(lines[n - 1].lstrip())
    key, value = (found[2], bare(found[3])) if found else ("", line)
    if key in _RANK:
        return (*_RANK[key], key, value) if value else None
    above = next((k for k in _keys_above(lines, n, column) if k in _RANK), None)
    return (*_RANK[above], key, value) if above else None


def list_item(lines: list[str], n: int) -> tuple[int, int] | None:
    """The first and last line of the list item that holds line n; None when it stands in no list."""
    column = None
    for at in range(n, 0, -1):
        text = lines[at - 1].lstrip()
        if not bare(text):
            continue
        indent = len(lines[at - 1]) - len(text)
        dash = text.startswith("- ")
        if column is None:
            column = indent
        elif indent >= column:
            continue
        column = indent
        if dash:
            last = at
            for end in range(at + 1, len(lines) + 1):
                if not bare(lines[end - 1]):
                    continue
                if len(lines[end - 1]) - len(lines[end - 1].lstrip()) <= indent:
                    break
                last = end
            return at, last
    return None
