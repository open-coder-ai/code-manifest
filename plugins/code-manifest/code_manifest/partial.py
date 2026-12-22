"""A partial clone holds only some file contents. The floor never fetches the rest; it says what to run."""

from __future__ import annotations

import re

from .ids import Store, git
from .text import say

_PARTIAL = r"^(extensions\.partialclone|remote\..*\.(promisor|partialclonefilter))$"
# A remote name from the project's settings goes into a command a person types, so only a plain one does.
_REMOTE = re.compile(r"remote\.([\w.-]+)\.(?:promisor|partialclonefilter) ")


def _missing(repo: str, commits: tuple[str, ...]) -> set[str] | None:
    """The file and tree ids these commits hold that the clone does not; None when git cannot list them."""
    listed = git(repo, "rev-list", "--objects", "--missing=print", "--no-walk", *commits)
    return None if listed is None else {line[1:] for line in listed.splitlines() if line.startswith("?")}


def _changed(repo: str, base: str, head: str) -> set[str]:
    """The ids on both sides of every file the range changes: what one diff of the range fetches."""
    raw = git(repo, "diff-tree", "-r", "--no-renames", "--no-abbrev", base, head) or ""
    return {oid for line in raw.splitlines() if line.startswith(":") for oid in line.split()[2:4]}


def left_out(repo: str, *commits: str) -> str | None:
    """A sentence with the command to run when a partial clone lacks contents of these commits, else None.

    A diff of the range is named when it fetches all that is missing; anything more needs everything.
    """
    if isinstance(repo, Store):
        return None
    settings = git(repo, "config", "--get-regexp", _PARTIAL)
    if not settings:
        return None
    missing = _missing(repo, commits)
    if missing == set():
        return None
    if missing is not None and len(commits) == 2 and missing <= _changed(repo, *commits):
        command = "git diff --no-ext-diff --no-textconv --stat " + " ".join(commits)
    else:
        remote = _REMOTE.search(settings)
        command = "git fetch --refetch --no-filter " + (remote[1] if remote else "origin")
    return say("partial_clone", command=command, repo=repo)
