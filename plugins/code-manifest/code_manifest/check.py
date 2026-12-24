"""`check`: what a person's "check this report" needs. The floor starts no agent; the skill starts one."""

from __future__ import annotations

import json
import secrets
from pathlib import Path

from . import __version__, folders, outfile
from .ids import git, resolve
from .revs import quoted
from .text import say, substitute

# The range a report was saved for, as given; the report itself keeps only the commit ids.
RANGE_FILE = "range.json"
BEFORE_FILE = "report.before-check.json"
NOTES_FILE = "check-notes.json"
NOTES_BYTES = 65536
_NOTES = outfile.record("verdict")
_PACKAGE = Path(__file__).parent


class CheckError(RuntimeError):
    """A reason no check is made; the message says why in one line."""


def write_range(out: Path, range_: str, base: str, head: str) -> None:
    """Beside a saved report, remember which range it was saved for."""
    data = (json.dumps({"range": range_, "base": base, "head": head}) + "\n").encode()
    _write(out / RANGE_FILE, data, outfile.record("range", "base", "head"))


def _write(path: Path, data: bytes, ours: outfile.Ours) -> None:
    """Write one file of the run folder, REPO/.code-manifest/run."""
    try:
        outfile.write(path, data, below=path.parents[2], ours=ours)
    except outfile.OutputError as exc:
        raise CheckError(str(exc)) from exc


def tracked(run: Path) -> bool:
    """True when git keeps the report of this run folder: then it came with the project."""
    listed = git(str(run.parent.parent), "ls-files", "-z", "--", ":(icase).code-manifest") or ""
    kept = {name.casefold() for name in listed.split("\0")}
    return bool(kept & {".code-manifest", ".code-manifest/run", ".code-manifest/run/report.json"})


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
    """(range, base, head) of the saved report; refused when there is none, it is tracked or it is stale."""
    if tracked(run):
        raise CheckError(say("report_tracked"))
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
    try:  # a verdict of an earlier check is not this one's
        outfile.remove(run / NOTES_FILE, below=run.parents[1], ours=_NOTES)
    except outfile.OutputError as exc:
        raise CheckError(str(exc)) from exc
    _write(run / BEFORE_FILE, (run / "report.json").read_bytes(), outfile.report)
    text = (_PACKAGE / "prompt_templates" / "checker.md").read_text(encoding="utf-8")
    # A word of its own for each check: no line of a quoted file can end the text given to the command early.
    end = "EOF_" + secrets.token_hex(8)
    root = Path(repo).resolve()
    return substitute(text, repo=root, quoted=quoted(str(root)), base=base, head=head, end=end)


def _verdict(data: bytes) -> list | None:
    """The notes of a verdict in the form asked for (none for a pass); None for anything else."""
    if len(data) > NOTES_BYTES:
        return None
    try:
        found = json.loads(data)
    except (ValueError, RecursionError):
        return None
    if not isinstance(found, dict) or found.get("verdict") not in ("pass", "revise"):
        return None
    if found["verdict"] == "pass":
        return []
    listed = found.get("notes")
    ok = isinstance(listed, list) and listed and all(isinstance(note, dict) for note in listed)
    return listed if ok else None


def take_notes(run: Path, data: bytes) -> None:
    """Keep the checker's verdict in the run folder, when there is a check it can belong to."""
    if not (run / BEFORE_FILE).is_file():
        raise CheckError(say("check_no_before"))
    if _verdict(data) is None:
        raise CheckError(say("notes_form"))
    _write(run / NOTES_FILE, data, _NOTES)


def reply(run: Path, path: str) -> bytes:
    """A checker's reply that the lead wrote to a file of the run folder, read up to the limit."""
    given = Path(path)
    try:
        if given.is_symlink() or given.resolve().parent != run or given.suffix != ".json":
            raise CheckError(say("reply_outside", path=path))
        with given.open("rb") as handle:
            return handle.read(NOTES_BYTES + 1)
    except OSError as exc:
        raise CheckError(say("reply_outside", path=path)) from exc


def notes(run: Path) -> list:
    """The notes the checker left; refused when it left none that can be read."""
    path = run / NOTES_FILE
    found = None if path.is_symlink() or not path.is_file() else _verdict(path.read_bytes())
    if found is None:
        raise CheckError(say("notes_none"))
    return found


def fix_lines(repo: str, run: Path) -> str:
    """What follows the explainer prompt when it is asked to fix: what to do, then the checker's notes."""
    text = (_PACKAGE / "templates" / "check_fix.txt").read_text(encoding="utf-8")
    # One note to a line, every character that could break one written out.
    return "\n" + substitute(text, repo=repo) + "".join(json.dumps(note) + "\n" for note in notes(run))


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
    if tracked(run):
        raise CheckError(say("report_tracked"))
    # Whatever the checker left in the report is what is being undone, so its content is not asked about.
    _write(run / "report.json", _before(run), outfile.any_content)


def restore(run: Path) -> None:
    """Before the fix: the checker has a shell, so undo anything it did to the report."""
    if (run / BEFORE_FILE).is_file() and changed(run):
        undo(run)
