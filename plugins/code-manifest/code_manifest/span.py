"""Which two commits a range is read between, and what stands in the folder beside them."""

from __future__ import annotations

import subprocess

from . import folders
from .ids import Store, git, git_command, git_names, resolve
from .text import say


def commits(repo: str, range_: str) -> tuple[str, str | None, str | None, str | None]:
    """(where git reads from, base, head, a line for the page) of BASE..HEAD.

    What a branch brings is counted from where it left the base, so base is their merge base. The line says
    so where that is another commit than the one named, and where the two have no commit in common.
    """
    where, *names = folders.locate(repo, range_)
    base, head = (resolve(where, name) for name in names)
    if isinstance(where, Store) or not base or not head:
        return where, base, head, None
    given = {side: _short(name) for side, name in zip(("base", "head"), names, strict=True)}
    found = (git(where, "merge-base", "--all", base, head) or "").split()
    if not found:
        return where, base, head, say("no_common", **given)
    if found == [base]:
        return where, base, head, None
    if len(found) > 1:
        return where, found[0], head, say("counted_of_several", commit=found[0][:7], n=len(found), **given)
    return where, found[0], head, say("counted_from", commit=found[0][:7], **given)


def _short(name: str) -> str:
    """A revision as a line names it: a full commit id cut short."""
    full = len(name) in (40, 64) and all(c in "0123456789abcdef" for c in name)
    return name[:7] if full else name


def same_commit(repo: str, range_: str) -> str | None:
    """Why the range itself holds no change, when its two names are one commit or head adds none to base."""
    where, *names = folders.locate(repo, range_)
    base, head = (resolve(where, name) for name in names)
    given = {side: _short(name) for side, name in zip(("base", "head"), names, strict=True)}
    if base == head:
        return say("none_same_commit", **given)
    if not isinstance(where, Store) and (git(where, "merge-base", "--all", base, head) or "").split() == [
        head
    ]:
        return say("none_no_commit", **given)
    return None


def uncommitted(repo: str) -> int | None:
    """How many files of the work folder hold changes no commit has; None when that cannot be told.

    Git's filters are programs that settings name, so each one the repository's own settings name is
    switched off for the question. The person's own, such as git-lfs, stay on: without them their files
    would read as changed. Submodules are not asked: git would read their own settings.
    """
    command, env = git_command(
        repo, "config", "-z", "--show-scope", "--name-only", "--get-regexp", r"^filter\..*\."
    )
    asked = subprocess.run(
        command, capture_output=True, encoding="utf-8", errors="replace", env=env, check=False
    )
    if asked.returncode not in (0, 1):  # 1: no filter is set. Else it is not known which are.
        return None
    parts = asked.stdout.split("\0")
    filters = {
        name.partition(".")[2].rpartition(".")[0]
        for scope, name in zip(parts[::2], parts[1::2], strict=False)
        if scope not in ("system", "global")
    }
    if any("=" in name for name in filters):  # such a name cannot be overridden on a command line
        return None
    off = [
        part
        for name in sorted(filters)
        for setting in ("clean=", "smudge=", "process=", "required=false")
        for part in ("-c", f"filter.{name}.{setting}")
    ]
    asked = (
        "status",
        "--porcelain",
        "-z",
        "--untracked-files=all",
        "--ignore-submodules=all",
        "--no-renames",
    )
    found = git_names(repo, *off, "--no-optional-locks", *asked)
    if found is None:
        return None
    return sum(1 for row in found.split("\0") if row and not row[3:].startswith(".code-manifest/"))
