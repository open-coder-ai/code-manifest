"""Earlier runs: move their files out of an explainer's way, and count the texts a new report shares."""

from __future__ import annotations

import json
import os
import re
import time
from fnmatch import fnmatchcase
from pathlib import Path

from . import outfile
from .text import say

OWN_FILES = (  # report.html and report-*.html are not here: another tool may have written them
    *("draft-*.json", "report.json", "code-manifest-report.html", "code-manifest-report-*.html"),
    *("flow-tries.json", "usage.json"),
    *("range.json", "report.before-check.json", "check-notes.json", "check-reply.json", "order-*.md"),
)
LONG_TEXT = 5  # words
MIN_SAME = 3  # one or two short facts can be worded alike by chance
SAME_PERCENT = 10
MARKER = "launch.json"  # the range last started and when
FRESH_SECONDS = 60 * 60
_VERSION = re.compile(r"\d+\.\d+\.\d+")


class MoveError(RuntimeError):
    """An earlier run's files could not be moved; the message names the path."""


def _refuse_link(path: Path) -> None:
    """Stop when a folder is a link or a junction: files must not be moved into or out of another place."""
    if path.is_symlink() or path.resolve() != path:
        raise MoveError(say("move_link", path=path))


def _new_folder(earlier: Path) -> Path:
    """Make earlier/<next number>; a folder another launch just made is never taken."""
    number = max((int(n) for n in os.listdir(earlier) if n.isdecimal()), default=0)
    while True:
        number += 1
        try:
            (earlier / str(number)).mkdir()
            return earlier / str(number)
        except FileExistsError:
            continue


def _put_back(names: list[str], run: Path, target: Path) -> list[str]:
    """Return moved files to the run folder, never over a newer one; the names that stayed behind."""
    stayed = []
    for name in names:
        try:
            if os.path.lexists(run / name):
                stayed.append(name)
            else:
                os.rename(target / name, run / name)
        except OSError:
            stayed.append(name)
    return stayed


def move_earlier(manifest: Path) -> tuple[Path | None, int]:
    """Move the files the floor wrote in manifest/run to manifest/earlier/<number>.

    Returns that folder (None when there was nothing to move) and how many other entries were left.
    """
    run, earlier = manifest / "run", manifest / "earlier"
    try:
        for folder in (manifest, run, earlier):
            _refuse_link(folder)
        if not run.exists():
            return None, 0
        with os.scandir(run) as entries:
            found = {e.name: e.is_file(follow_symlinks=False) for e in entries}
        own = sorted(
            n for n, is_file in found.items() if is_file and any(fnmatchcase(n, p) for p in OWN_FILES)
        )
        if not own:
            return None, len(found)
        earlier.mkdir(exist_ok=True)
        target = _new_folder(earlier)
    except OSError as exc:
        raise MoveError(say("move_failed", path=exc.filename or run, reason=exc.strerror)) from exc
    moved: list[str] = []
    for name in own:
        try:
            os.rename(run / name, target / name)
        except FileNotFoundError:
            continue  # a launch running at the same time took it
        except OSError as exc:
            stayed = _put_back(moved, run, target)
            message = say("move_failed", path=run / name, reason=exc.strerror)
            if stayed:
                message += " " + say("move_stayed", folder=target)
            else:
                target.rmdir()
            raise MoveError(message) from exc
        moved.append(name)
    if not moved:
        target.rmdir()
        return None, len(found) - len(own)
    return target, len(found) - len(own)


def _range_of(report: Path) -> str | None:
    """The base..head a saved report was made for; None when it cannot be told."""
    try:
        run = json.loads(report.read_text(encoding="utf-8"))["run"]
        return run["base"] + ".." + run["head"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None


def just_started(manifest: Path, key: str) -> bool:
    """Was this range started under an hour ago, with no report saved since? A doubtful marker says no."""
    marker = manifest / MARKER
    try:
        if marker.is_symlink():
            return False
        data = json.loads(marker.read_text(encoding="utf-8"))
        recent = data["range"] == key and 0 <= time.time() - data["time"] < FRESH_SECONDS
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
        return False
    return recent and _range_of(manifest / "run" / "report.json") != key


def mark_started(manifest: Path, key: str) -> None:
    """Remember the range and time of a start; a marker that cannot be written only loses the guard."""
    marker = manifest / MARKER
    try:
        if marker.is_symlink():
            marker.unlink()
        data = (json.dumps({"range": key, "time": time.time()}) + "\n").encode("utf-8")
        outfile.write(marker, data, below=manifest.parent, ours=outfile.record("range"))
    except OSError:
        pass


def long_texts(report: dict) -> set[str]:
    """The distinct texts of a report that two independent writers would not share by chance.

    Titles, explanations, examples, condition effects and outcomes of five words or more. A text that
    holds a version number is a fact with little choice of words, so it is left out.
    """
    texts: list[object] = []
    for rule in _dicts(report.get("rules")):
        before = rule.get("before") if isinstance(rule.get("before"), dict) else {}
        texts.append(rule.get("title"))
        for part in (rule.get("explanation"), rule.get("example"), before.get("explanation")):
            texts.append(part.get("text") if isinstance(part, dict) else part)
        for body in (rule, before):
            texts += [d.get("effect") for d in _dicts(body.get("decisions"))]
            texts += [
                f"{o.get('operation') or ''} {o.get('target') or ''}" for o in _dicts(body.get("outcomes"))
            ]
    return {
        " ".join(t.split())
        for t in texts
        if isinstance(t, str) and len(t.split()) >= LONG_TEXT and not _VERSION.search(t)
    }


def _dicts(value: object) -> list[dict]:
    """The objects of a list; an earlier report is read from disk and may hold anything."""
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def copied_count(report: dict, manifest: Path, base: str, head: str) -> dict | None:
    """{"same", "of"} against the earlier report of this base and head that shares the most; None below the limit."""
    mine = long_texts(report)
    same = 0
    for path in (manifest / "earlier").glob("*/report.json"):
        try:
            if path.resolve() != path:
                continue
            old = json.loads(path.read_text(encoding="utf-8"))
            run = old["run"]
            if (run["base"], run["head"]) != (base, head):
                continue
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            continue
        same = max(same, len(mine & long_texts(old)))
    if same < MIN_SAME or same * 100 < len(mine) * SAME_PERCENT:
        return None
    return {"same": same, "of": len(mine)}
