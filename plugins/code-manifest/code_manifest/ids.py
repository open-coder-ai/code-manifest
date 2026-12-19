"""Source reading and rule ids for the report."""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path


def flat(text: str) -> str:
    """Text with runs of white space collapsed to one space."""
    return re.sub(r"\s+", " ", text).strip()


def git(repo: str, *args: str) -> str | None:
    """Output of a git command in repo, decoded as UTF-8 whatever the locale; None when it fails."""
    cmd = ["git", "-C", repo, *args]
    done = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", check=False)
    return done.stdout if done.returncode == 0 else None


def norm_file(file: str) -> str:
    """A file name as git spells it: forward slashes, no leading ./ and no doubled slashes."""
    return re.sub(r"/+", "/", file.replace("\\", "/")).removeprefix("./")


def read_source(repo: str, commit: str | None, file: str) -> str | None:
    """File text at a commit when one is given, else from the working tree; None if unreadable."""
    file = norm_file(file)
    if commit:
        return git(repo, "show", commit + ":" + file)
    path = Path(repo) / file
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None


def resolve(repo: str, rev: str | None) -> str | None:
    """The full commit id a revision names in repo; None when it names no commit."""
    out = git(repo, "rev-parse", "--verify", "--quiet", rev + "^{commit}") if rev else None
    return out.strip() if out else None


def assign_ids(report: dict) -> dict:
    """Give each rule an id from the file and function it cites first; a repeat gets a counter."""
    seen: dict[str, int] = {}
    for rule in report.get("rules") or []:
        cites = [
            i["citation"] for k in ("outcomes", "decisions") for i in rule.get(k) or [] if i.get("citation")
        ]
        where = (
            [cites[0]["file"], (cites[0].get("function") or "")] if cites else [rule.get("entry_point", "")]
        )
        base = hashlib.sha1("|".join(where).encode()).hexdigest()[:12]
        seen[base] = seen.get(base, 0) + 1
        rule["id"] = base if seen[base] == 1 else base + "-" + str(seen[base])
    return report
