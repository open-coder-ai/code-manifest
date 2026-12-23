"""`check`: what a person's "check this report" needs. The floor starts no agent; the skill starts one."""

from __future__ import annotations

import json
from pathlib import Path

from . import __version__, folders
from .ids import resolve
from .text import say, substitute

# The range a report was saved for, as given; the report itself keeps only the commit ids.
RANGE_FILE = "range.json"
BEFORE_FILE = "report.before-check.json"
_PACKAGE = Path(__file__).parent


class CheckError(RuntimeError):
    """A reason no check is made; the message says why in one line."""


def write_range(out: Path, range_: str, base: str, head: str) -> None:
    """Beside a saved report, remember which range it was saved for."""
    _write(out / RANGE_FILE, (json.dumps({"range": range_, "base": base, "head": head}) + "\n").encode())


def _write(path: Path, data: bytes) -> None:
    """Write one file of the run folder, never through a link."""
    if path.is_symlink() or path.parent.resolve() != path.parent:
        raise CheckError(say("check_link", path=path))
    path.write_bytes(data)


def _load(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None


def _commits(repo: str, range_: str) -> list[str | None]:
    """What the two sides of a range name today; [] when it is not BASE..HEAD."""
    found = folders.locate(repo, range_)
    return [resolve(found[0], rev) for rev in found[1:]] if found else []


def saved(repo: str, run: Path, asked: str | None = None) -> tuple[str, str, str]:
    """(range, base, head) of the saved report; refused when there is none or it is stale."""
    report = _load(run / "report.json")
    if not isinstance(report, dict) or not isinstance(made := report.get("run"), dict):
        raise CheckError(say("check_none"))
    if made.get("folders"):
        raise CheckError(say("check_folders"))
    base, head = made.get("base"), made.get("head")
    kept = _load(run / RANGE_FILE)
    if not isinstance(kept, dict) or (kept.get("base"), kept.get("head")) != (base, head):
        # The same version that reads writes the range beside a report, except one older than this.
        raise CheckError(say("check_unknown" if made.get("version") == __version__ else "check_older"))
    range_ = str(kept.get("range"))
    if _commits(repo, range_) != [base, head]:
        raise CheckError(say("check_stale", range=range_))
    if asked is not None and _commits(repo, asked) != [base, head]:
        raise CheckError(say("check_range", range=asked))
    return range_, str(base), str(head)


def prompt(repo: str, run: Path, base: str, head: str) -> str:
    """Keep the report as it is now, and give the checker's whole prompt."""
    _write(run / BEFORE_FILE, (run / "report.json").read_bytes())
    text = (_PACKAGE / "prompt_templates" / "checker.md").read_text(encoding="utf-8")
    return substitute(text, repo=Path(repo).resolve(), base=base, head=head)


def fix_lines(repo: str) -> str:
    """What follows the explainer prompt when it is asked to fix; the checker's notes come after it."""
    text = (_PACKAGE / "templates" / "check_fix.txt").read_text(encoding="utf-8")
    return "\n" + substitute(text, repo=repo)


def _before(run: Path) -> bytes:
    path = run / BEFORE_FILE
    if path.is_symlink() or not path.is_file():
        raise CheckError(say("check_no_before"))
    return path.read_bytes()


def changed(run: Path) -> bool:
    """Is the saved report another one than before the check?"""
    before = _before(run)
    try:
        return (run / "report.json").read_bytes() != before
    except OSError:
        return True


def undo(run: Path) -> None:
    """Put the report from before the check back, byte for byte."""
    _write(run / "report.json", _before(run))


def restore(run: Path) -> None:
    """Before the fix: the checker has a shell, so undo anything it did to the report."""
    if (run / BEFORE_FILE).is_file() and changed(run):
        undo(run)
