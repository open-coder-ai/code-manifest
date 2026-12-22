"""What counts as a link: a path that stands for another path."""

from __future__ import annotations

import os
import stat
from pathlib import Path

# The bit of a Windows reparse tag that means "stands for another path": symbolic links and junctions.
# A cloud folder such as OneDrive's is a reparse point without it, and is an ordinary folder.
_NAME_SURROGATE = 0x20000000


def is_link(path: str | os.PathLike) -> bool:
    """True for a symbolic link or a Windows junction; False for anything else, or nothing."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_reparse_tag", 0) & _NAME_SURROGATE)


def within(path: Path, root: Path) -> bool:
    """True when path is root or lies inside it, by identity, so the letter case of a name does not matter."""
    return root.exists() and any(p.exists() and os.path.samefile(p, root) for p in (path, *path.parents))
