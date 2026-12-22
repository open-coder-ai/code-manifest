"""The git to start: never one that lies in the project being explained.

A start by the bare name "git" lets the system choose, and Windows looks into the current folder before PATH
(a relative or empty PATH entry does the same elsewhere). So git comes from absolute PATH entries only, and
is started by its full path.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from .links import within
from .text import say

NAME = "git.exe" if os.name == "nt" else "git"


class GitMissing(RuntimeError):
    """No absolute PATH entry holds a git that lies outside the project."""


def git_exe(folder: str) -> str:
    """The full path of the git to start for work on folder."""
    return _find(os.environ.get("PATH", os.defpath), os.path.abspath(folder))


def _project(folder: str) -> Path:
    """The git work tree that holds folder, or folder itself when no work tree does."""
    start = Path(folder).resolve()
    return next((p for p in (start, *start.parents) if os.path.lexists(p / ".git")), start)


def _absolute(entry: str) -> bool:
    """True when a PATH entry names one folder whatever the current folder is; on Windows that needs a drive."""
    return os.path.isabs(entry) and (os.name != "nt" or bool(os.path.splitdrive(entry)[0]))


@lru_cache
def _find(search: str, folder: str) -> str:
    """The first git on an absolute entry of search that is not in folder's project, links followed or not."""
    root = _project(folder)
    for entry in search.split(os.pathsep):
        if os.name == "nt":
            entry = entry.strip('"')
        found = os.path.join(entry, NAME)
        if not _absolute(entry) or not os.path.isfile(found) or not os.access(found, os.X_OK):
            continue
        if not any(within(Path(p), root) for p in (os.path.abspath(found), os.path.realpath(found))):
            return found
    raise GitMissing(say("git_missing"))
