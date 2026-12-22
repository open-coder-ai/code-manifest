"""A partial clone holds only some file contents. The floor never fetches the rest; it says what to run."""

from __future__ import annotations

import re

from .ids import Store, git
from .text import say

_PARTIAL = r"^(extensions\.partialclone|remote\..*\.(promisor|partialclonefilter))$"
# One line of output, and git fetches all the contents both sides need in one batch.
_DIFF = "git diff --no-ext-diff --no-textconv --shortstat"
_EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"  # the one SHA-1 repositories know without holding it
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


def _commands(repo: str, commits: tuple[str, ...], missing: set[str] | None, settings: str) -> list[str]:
    """What fills the gap. One diff of the range when that fetches all that is missing; else a diff from the
    empty tree, which fetches one whole snapshot, and then the range's diff for the old side of what changed.
    """
    between = [f"{_DIFF} {' '.join(commits)}"] if len(commits) == 2 else []
    if between and missing is not None and missing <= _changed(repo, *commits):
        return between
    if len(commits[-1]) == len(_EMPTY_TREE):
        return [f"{_DIFF} {_EMPTY_TREE} {commits[-1]}", *between]
    remote = _REMOTE.search(settings)  # another hash has another empty tree: ask for everything
    return ["git fetch --refetch --no-filter " + (remote[1] if remote else "origin")]


def left_out(repo: str, *commits: str) -> str | None:
    """A sentence with what to run when a partial clone lacks contents of these commits, else None."""
    if isinstance(repo, Store):
        return None
    settings = git(repo, "config", "--get-regexp", _PARTIAL)
    if not settings:
        return None
    missing = _missing(repo, commits)
    if missing == set():
        return None
    commands = " and then ".join(f"`{command}`" for command in _commands(repo, commits, missing, settings))
    return say("partial_clone", commands=commands, repo=repo)
