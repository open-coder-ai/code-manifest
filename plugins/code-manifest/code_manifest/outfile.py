"""The one way the program writes or removes a file in a person's folders.

Never through a link at any part of the path below the repository, never over a file that is not this
program's output, and written beside the file and renamed into place. Folders above the repository may be
links.
"""

from __future__ import annotations

import json
import os
import stat
from collections.abc import Callable
from pathlib import Path

from .links import is_link
from .text import say

Ours = Callable[[bytes], bool]


class OutputError(OSError):
    """A file is not written or removed; the message says why."""


def page(data: bytes) -> bool:
    """A page this program drew, of any version."""
    return data.startswith(b"<!doctype html>") and b'<span class="brand">Code manifest</span>' in data


def record(*keys: str) -> Ours:
    """A JSON object that holds these keys."""

    def ours(data: bytes) -> bool:
        try:
            found = json.loads(data)
        except (ValueError, RecursionError):
            return False
        return isinstance(found, dict) and all(key in found for key in keys)

    return ours


report = record("schema_version", "kind")


def order(data: bytes) -> bool:
    """The instructions this program wrote for a helper."""
    # The checker's first line is about its reply; who it is comes right after.
    return (
        data.startswith(b"Explain this change. Repository: ") or b"You check one saved report " in data[:200]
    )


def any_content(_: bytes) -> bool:
    """For a file whose owner the caller has established itself; it says how where it passes this."""
    return True


def _target(path: str | os.PathLike, below: str | os.PathLike | None, make: bool) -> Path:
    """The path to act on, refused when a part of it below the repository is a link.

    A path outside the repository, or with none named, is checked at its last part only.
    """
    target = Path(os.path.abspath(path))
    base = None
    if below is not None and os.path.isdir(below):
        outermost_first = reversed(target.parents)
        base = next((p for p in outermost_first if p.is_dir() and os.path.samefile(p, below)), None)
    if base is None:
        base = target.parent
    parts = target.relative_to(base).parts
    step = base
    for number, part in enumerate(parts, 1):
        step = step / part
        if is_link(step):
            raise OutputError(say("out_link", path=step))
        if number < len(parts) and make:
            step.mkdir(exist_ok=True)
    return target


def write(
    path: str | os.PathLike,
    data: bytes,
    *,
    below: str | os.PathLike | None,
    ours: Ours,
    mode: int | None = None,
) -> None:
    """Put data at path, making the folders between it and the repository."""
    target = _target(path, below, make=True)
    if os.path.lexists(target):
        if not target.is_file() or not ours(target.read_bytes()):
            raise OutputError(say("out_not_ours", path=target))
        mode = stat.S_IMODE(os.lstat(target).st_mode) if mode is None else mode
    temporary = target.with_name(f".cm-{os.urandom(8).hex()}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    try:
        with os.fdopen(os.open(temporary, flags, 0o666), "wb") as handle:
            handle.write(data)
        if mode is not None:
            os.chmod(temporary, mode)
        os.replace(temporary, target)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


def remove(path: str | os.PathLike, *, below: str | os.PathLike | None, ours: Ours) -> None:
    """Delete a file of this program when it is there; anything else is left as it is."""
    target = _target(path, below, make=False)
    if target.is_file() and ours(target.read_bytes()):
        target.unlink()
