"""The one check of a revision, range or path that comes from outside.

A revision or range goes into git's arguments, and into command lines that an agent or a person types. So it
may not start like an option, and holds only characters no shell reads as more than themselves inside quotes
or out: letters and digits of any language and a few marks.
"""

from __future__ import annotations

import os
import shlex
import unicodedata
from pathlib import Path

_MARKS = frozenset("_-./+@#,=~^:")


def plain(rev: str) -> bool:
    """True for one revision that git and a shell both take as the name it is."""
    return (
        bool(rev)
        and rev[0] not in "-~#"
        and all(c in _MARKS or unicodedata.category(c)[0] in "LMN" for c in rev)
    )


def plain_range(range_: str) -> bool:
    """True for a range whose two sides are each plain; an empty side is git's HEAD."""
    base, _, head = range_.partition("..")
    return (not base or plain(base)) and (not head or plain(head.removeprefix(".")))


def quoted(path: str) -> str:
    """A path as an argument of a command line, so that nothing in it is run or filled in by a shell.

    Double quotes where they hold it as it is, which every shell reads. Single quotes where they would not:
    bash and Git Bash take what stands in those letter for letter.
    """
    inert = not any(c in path for c in '"$`\n') and "\\\\" not in path
    return f'"{path}"' if inert else shlex.quote(path)


def inside(repo: str, file: str) -> Path | None:
    """Where file lies in the repository's folder, links followed; None when that is outside it."""
    try:
        path = (Path(repo) / file).resolve()
        root = Path(repo).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    return path if os.path.commonpath([path, root]) == str(root) else None
