"""Select text files once for both the zero-context floor and the explainer's diff."""

from __future__ import annotations

import json
import re
import subprocess
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from fnmatch import fnmatchcase
from itertools import groupby
from pathlib import Path
from tempfile import TemporaryDirectory

from .defs import Definition, definitions
from .folders import info, left_out_rows
from .ids import Store, git, git_command, norm_file, read_source
from .pairing import tokens
from .text import say

_DATA = Path(__file__).parent / "data"
_DRIVERS = json.loads((_DATA / "diff_drivers.json").read_text(encoding="utf-8"))
_SKIP = json.loads((_DATA / "skip_files.json").read_text(encoding="utf-8"))
EOL_NAMED = 20
# Changed lines with no definition are one region when this many unchanged lines, or fewer, part them.
_NEAR = 10
# Two functions with this much of their code in common are one, renamed.
_CARRIED = 0.6
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$", re.MULTILINE)


class InspectionError(RuntimeError):
    """Git could not supply a complete set of changes."""


@dataclass
class Changes:
    python: dict[str, dict[str, list[tuple[int, int]]]] = field(default_factory=dict)
    regions: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    patch: str = ""
    attributes_changed: bool = False
    line_endings_only: list[str] = field(default_factory=list)
    # The new name of each renamed file, to its old one.
    renamed: dict[str, str] = field(default_factory=dict)

    def warnings(self) -> list[str]:
        found = [say("warn_skipped", **item) for item in self.skipped]
        if self.attributes_changed:
            found.append(say("warn_gitattributes"))
        if names := self.line_endings_only:
            more = len(names) - EOL_NAMED
            listed = ", ".join(names[:EOL_NAMED]) + (f" and {more} more" if more > 0 else "")
            found.append(say("warn_line_endings", count=len(names), files=listed))
        return found


def overlaps(region: dict, citation: dict, side: str, context: int = 0) -> bool:
    """Does the citation touch a range on this side, optionally allowing nearby lines?

    Near counts from the place too where the change only inserts or only removes, so that side has no line.
    """
    if norm_file(citation["file"]) != region["file"]:
        return False
    lo = citation["start_line"]
    hi = citation.get("end_line", lo)
    spans = [*region[side], *(region.get("near", {}).get(side, []) if context else [])]
    return any(lo <= end + context and hi >= start - context for start, end in spans)


def _blob_is_text(repo: str, oid: str) -> bool | None:
    """True when the blob has no NUL in its first 8000 bytes; None when that side is absent."""
    if set(oid) <= {"0"}:
        return None
    cmd, env = git_command(repo, "cat-file", "-p", oid)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
    stdout = proc.stdout
    try:
        prefix = stdout.read(8000) if stdout else b""
    finally:
        if stdout:
            stdout.close()
        proc.wait()
    # Closing stdout after 8000 bytes can make Git exit non-zero on a large blob.
    if proc.returncode and len(prefix) < 8000:
        raise InspectionError("git cat-file could not read a changed file.")
    return b"\0" not in prefix


def _binary_skip_reason(repo: str, old: str, new: str) -> str:
    """Name a numstat binary skip from the blob bytes, not from Git's attributes."""
    if any(_blob_is_text(repo, oid) for oid in (old, new)):
        return "marked binary by .gitattributes"
    return "binary"


def _sizes(repo: str, objects: set[str]) -> dict[str, int]:
    """Read blob sizes in one batch without checking out either revision."""
    if not objects:
        return {}
    cmd, env = git_command(repo, "cat-file", "--batch-check=%(objectname) %(objectsize)")
    done = subprocess.run(
        cmd,
        env=env,
        input="".join(oid + "\n" for oid in objects).encode("ascii"),
        capture_output=True,
        check=False,
    )
    if done.returncode:
        raise InspectionError("git cat-file could not read file sizes.")
    output = done.stdout.decode("ascii")
    sizes = {oid: int(size) for oid, size in map(str.split, output.splitlines()) if size.isdecimal()}
    if sizes.keys() != objects:
        raise InspectionError("git cat-file did not return all requested file sizes.")
    return sizes


def _select(repo: str, diff: tuple[str, ...], result: Changes) -> dict[str, str]:
    """The raw records give blob ids, then numstat gives binary flags in the same path order."""
    stats = git(repo, *diff, "--raw", "--no-abbrev", "--numstat", "-z", "--")
    if stats is None:
        raise InspectionError("git diff could not list changed files.")
    records = deque(stats.split("\0")[:-1])
    blobs = {}
    objects = set()
    while records and records[0].startswith(":"):
        old_mode, new_mode, old, new, status = records.popleft()[1:].split()
        file = records.popleft()
        blobs[file] = old, new, status, old_mode, new_mode
        if file == ".gitattributes" or file.endswith("/.gitattributes"):
            result.attributes_changed = True
        if not file.endswith(".py"):
            for mode, oid in ((old_mode, old), (new_mode, new)):
                # Absent sides and submodule commits have no blob to measure.
                if mode not in ("000000", "160000"):
                    objects.add(oid)
    sizes = _sizes(repo, objects)
    files = {}
    for row in records:
        added, _, file = row.split("\t", 2)
        old, new, status, old_mode, new_mode = blobs[file]
        # Gitlink ids are submodule commits, not blobs in this repository.
        if "160000" in (old_mode, new_mode):
            result.skipped.append({"file": file, "reason": "submodule"})
            continue
        if added == "-":
            result.skipped.append({"file": file, "reason": _binary_skip_reason(repo, old, new)})
            continue
        if file.endswith(".py"):
            files[file] = status
            continue
        pattern = next(
            (p for p in _SKIP["patterns"] if fnmatchcase(file, p) or fnmatchcase(file, "*/" + p)), None
        )
        if pattern:
            reason = "matches " + pattern
        elif max(sizes.get(old, 0), sizes.get(new, 0)) > _SKIP["max_bytes"]:
            reason = f"over {_SKIP['max_bytes']} bytes"
        else:
            files[file] = status
            continue
        result.skipped.append({"file": file, "reason": reason})
    return files


def _batches(files: dict[str, str], filtered: bool) -> Iterator[tuple[list[str], list[str]]]:
    """Limit path arguments on Windows and preserve Git's order across batches."""
    if not filtered:
        if files:
            yield list(files), ["--"]
        return
    # Literal paths still select descendants. Separate additions and deletions so a
    # file replaced by a directory cannot pull skipped children into its patch.
    for status, paths in groupby(files, key=files.get):
        flags = ["--diff-filter=" + status, "--"]
        batch = []
        length = 0
        for file in paths:
            if length >= 16000:
                yield batch, flags + batch
                batch = []
                length = 0
            batch.append(file)
            length += len(file) + 3
        yield batch, flags + batch


def renamed_files(repo: str, sides: tuple[str, ...]) -> dict[str, str]:
    """By new name, the old name of each file git takes to be renamed."""
    found = git(repo, "diff", "--no-ext-diff", "--no-textconv", "-M", "--name-status", "-z", *sides, "--")
    if found is None:
        raise InspectionError("git diff could not list renamed files.")
    parts = deque(found.split("\0")[:-1])
    out = {}
    while parts:
        status, name = parts.popleft(), parts.popleft()
        if status.startswith(("R", "C")):
            new = parts.popleft()
            if status.startswith("R"):
                out[new] = name
    return out


def _spans(patch: str, side: int) -> list[tuple[int, int] | None]:
    """Each hunk's lines on one side; None where the side has none."""
    found = []
    for m in _HUNK.finditer(patch):
        lo, n = int(m[1 + 2 * side]), int(m[2 + 2 * side] or 1)
        found.append((lo, lo + n - 1) if n else None)
    return found


def _places(patch: str, side: int) -> list[tuple[int, int] | None]:
    """For each hunk without a line on one side, the line of that side it stands after."""
    found = []
    for m in _HUNK.finditer(patch):
        lo, n = int(m[1 + 2 * side]), int(m[2 + 2 * side] or 1)
        found.append(None if n else (max(lo, 1), max(lo, 1)))
    return found


def _definition_name(found: tuple[list[Definition], list[Definition]], hunk: tuple) -> str | None:
    """The name of one hunk, from a definition line only: one among its lines, else one that holds them."""
    for defs, span in ((found[1], hunk[1]), (found[0], hunk[0])):
        if span and (inside := [d for d in defs if span[0] <= d.line <= span[1]]):
            return inside[0].name
    side = 1 if hunk[1] else 0
    lo, hi = hunk[side]
    holding = [d for d in found[side] if d.line < lo and hi <= d.end]
    return max(holding, key=lambda d: d.line).name if holding else None


def _removed(found: tuple, names: list, spans: list, texts: tuple[str, str]) -> list[Definition]:
    """Functions whose every line the change took out, whatever new one stands in their place.

    One whose code a new function carries on under another name was renamed, not removed.
    """
    lines = [text.splitlines() for text in texts]

    def code(side: int, d: Definition) -> list[str]:
        short = d.name.rsplit(".", 1)[-1]
        return [t for t in tokens("\n".join(lines[side][d.line - 1 : d.end])) if t != short]

    added = [code(1, d) for d in found[1] if d.kind == "function" and d.name not in names[0]]
    return [
        d
        for d in found[0]
        if d.kind == "function"
        and d.name not in names[1]
        # A diff may keep a closing bracket, which the next function's end matches.
        and all(
            any(lo <= n <= hi for lo, hi in spans) or not lines[0][n - 1].strip(" \t)}];,")
            for n in range(d.line, d.end + 1)
        )
        and not any(
            SequenceMatcher(None, code(0, d), new, autojunk=False).ratio() >= _CARRIED for new in added
        )
    ]


def lines_name(sides: dict) -> str:
    """The name of a region no definition line names."""
    spans = sides["new"] or sides["old"]
    lo, hi = min(a for a, _ in spans), max(b for _, b in spans)
    return f"line {lo}" if lo == hi else f"lines {lo} to {hi}"


def _collect(result: Changes, file: str, patch: str, read: Callable[[int, str], str]) -> None:
    """Group the hunks of one file by the definition that names them, else by where they are."""
    language = next((d for p, d in _DRIVERS.items() if fnmatchcase(file, p)), None)
    every = zip(_spans(patch, 0), _spans(patch, 1), _places(patch, 0), _places(patch, 1), strict=True)
    found_hunks = [(old, new, (was, now)) for old, new, was, now in every if old or new]
    hunks = [h[:2] for h in found_hunks]
    if file.endswith(".py"):
        ranges = result.python.setdefault(file, {"old": [], "new": []})
        for hunk in hunks:
            for side, span in zip(("old", "new"), hunk, strict=True):
                if span:
                    ranges[side].append(span)
        return
    if not hunks:
        return
    found = tuple(definitions(read(side, file), file) for side in (0, 1))
    # A renamed file's names are those it had, and has, under either of its two names.
    other = result.renamed.get(file, file), next((n for n, o in result.renamed.items() if o == file), file)
    names = [
        {d.name for d in (found[side] if path == file else definitions(read(side, path), path))}
        for side, path in enumerate(other)
    ]
    groups: dict = {}
    loose: list[tuple] = []
    for old, new, places in found_hunks:
        hunk = old, new
        name = _definition_name(found, hunk)
        if name is None:
            near = loose and (hunk[1] and loose[-1][1] and hunk[1][0] - loose[-1][1][1] - 1 <= _NEAR)
            if near:
                key = loose[-1][2]
            else:
                key = (None, len(loose))
            loose.append((*hunk, key))
        else:
            key = name
        ranges = groups.setdefault(key, {"old": [], "new": []})
        for side, span, place in zip(("old", "new"), hunk, places, strict=True):
            if span:
                ranges[side].append(span)
            elif place:
                ranges.setdefault("near", {}).setdefault(side, []).append(place)
    for gone in _removed(found, names, [old for old, _ in hunks if old], (read(0, file), read(1, file))):
        groups.setdefault(gone.name, {"old": [(gone.line, gone.end)], "new": []})
    for key, sides in groups.items():
        if isinstance(key, str):
            name = key
            there = [key in found_names for found_names in names]
        else:
            name = lines_name(sides)
            there = [bool(sides["old"]), bool(sides["new"])]
        change = "changed" if all(there) else "added" if there[1] else "removed"
        result.regions.append(dict(file=file, name=name, change=change, language=language, **sides))


def inspect_range(repo: str, base: str, head: str, *, show_diff: bool = False) -> Changes:
    """Use temporary Git attributes for every diff, closing the file before Git reads it on Windows."""
    result = Changes()
    # A store's index holds the after tree. Git reads .gitattributes from an index it has loaded, which a
    # comparison with the index does and a comparison of two trees does not.
    sides = ("--cached", base) if isinstance(repo, Store) else (base, head)
    with TemporaryDirectory() as folder:
        attrs = Path(folder) / "attributes"
        attrs.write_text("".join(f"{p} diff={d}\n" for p, d in _DRIVERS.items()), encoding="utf-8")
        diff = (
            "-c",
            f"core.attributesFile={attrs}",
            "--literal-pathspecs",
            "diff",
            "--no-color",
            "--no-renames",
            "--no-ext-diff",
            "--no-textconv",
            *sides,
        )
        files = _select(repo, diff, result)
        result.renamed = renamed_files(repo, sides) if not show_diff else {}

        def read(side: int, file: str) -> str:
            return read_source(repo, (base, head)[side], file) or ""

        for batch, args in _batches(files, bool(result.skipped)):
            patch = git(repo, *diff, "-U5" if show_diff else "-U0", *args)
            if not patch:
                raise InspectionError(f"git diff returned no patch for {batch[0]}.")
            if show_diff:
                result.patch += patch
                continue
            # Use unquoted -z names. A type change has both a deletion and an addition patch.
            sections = iter(re.split(r"^diff --git ", patch, flags=re.MULTILINE)[1:])
            for file in batch:
                try:
                    section = next(sections)
                    if files[file] == "T":
                        section += next(sections)
                except StopIteration as exc:
                    raise InspectionError(f"git diff returned an incomplete patch for {file}.") from exc
                _collect(result, file, section, read)
    if isinstance(repo, Store):
        record = info(repo)
        result.skipped += left_out_rows(record)
        result.line_endings_only = record["line_endings_only"]
    for region in result.regions:
        file = region["file"]
        if old := result.renamed.get(file):
            region["renamed_from"] = old
        elif new := next((n for n, o in result.renamed.items() if o == file), None):
            region["renamed_to"] = new
    result.regions.sort(
        key=lambda r: (r["file"], min(lines[0][0] for lines in (r["old"], r["new"]) if lines))
    )
    return result
