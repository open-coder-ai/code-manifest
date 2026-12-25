"""Select text files once for both the zero-context floor and the explainer's diff."""

from __future__ import annotations

import json
import re
import subprocess
from bisect import bisect_left
from collections import Counter, deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from fnmatch import fnmatchcase
from itertools import accumulate, chain, groupby
from pathlib import Path
from tempfile import TemporaryDirectory

from .defs import Definition, definitions, unread
from .folders import info, left_out_rows
from .holders import Holders
from .ids import Store, git, git_command, git_names, norm_file, read_source
from .names import argument, printable, shown
from .pairing import tokens
from .readable import TOO_LARGE
from .text import say

_DATA = Path(__file__).parent / "data"
_DRIVERS = json.loads((_DATA / "diff_drivers.json").read_text(encoding="utf-8"))
_SKIP = json.loads((_DATA / "skip_files.json").read_text(encoding="utf-8"))
EOL_NAMED = 20
# Changed lines with no definition are one region when this many unchanged lines, or fewer, part them.
_NEAR = 10
# Two functions with this much of their code in common are one, renamed.
_CARRIED = 0.6
# Telling renames from removals compares functions with each other. Past these sizes a function counts as
# removed without the comparison: lines read for it, and tokens of one times tokens of the other.
_COMPARED_LINES = 200_000
_COMPARED_TOKENS = 30_000_000
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$", re.MULTILINE)
# The ids of a file with nothing in it, in a repository of either hash.
_EMPTY = frozenset(
    [
        "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391",
        "473a0f4c3be8a93681a267e3b1e9a7dcda1185436fe141f7749120a303721813",
    ]
)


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
    # The new names of the renamed files whose content differs from the old one's.
    edited: set[str] = field(default_factory=set)
    # Files whose definitions are not read, each with the reason.
    unread: list[dict] = field(default_factory=list)

    def path(self, file: str, side: int) -> str:
        """The name a file listed here has at base (side 0) or head (side 1)."""
        return self.renamed.get(file, file) if side == 0 else file

    def not_explained(self) -> list[dict]:
        """The page's rows: the files left out, and those whose functions are not listed.

        A row's kind says that the file's content was read: "mode" or "unlisted". A row without one was not.
        """
        rows = list(self.skipped)
        for item in self.unread:
            large = item["reason"] == TOO_LARGE
            reason = say("unlisted_large") if large else say("unlisted", reason=item["reason"])
            rows.append({"file": item["file"], "reason": reason, "kind": "unlisted"})
        return rows

    def warnings(self) -> list[str]:
        found = [say("warn_skipped", file=item["file"], reason=item["reason"]) for item in self.skipped]
        found += [say("warn_unread", **item) for item in self.unread]
        if self.attributes_changed:
            found.append(say("warn_gitattributes"))
        if names := self.line_endings_only:
            more = len(names) - EOL_NAMED
            listed = ", ".join(map(printable, names[:EOL_NAMED])) + (f" and {more} more" if more > 0 else "")
            found.append(say("warn_line_endings", count=len(names), files=listed))
        return found


def overlaps(region: dict, citation: dict, side: str, context: int = 0) -> bool:
    """Does the citation touch a range on this side, optionally allowing nearby lines?

    Near counts from the place too where the change only inserts or only removes, so that side has no line.
    """
    file = region.get("renamed_from", region["file"]) if side == "old" else region["file"]
    if citation["file"] != file and norm_file(citation["file"]) != file:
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


def _mode_change(old: tuple[str, str], new: tuple[str, str]) -> str | None:
    """What to say of a file whose (mode, id) changed in a way its lines do not show; None otherwise."""
    (old_mode, old_oid), (new_mode, new_oid) = old, new
    if old_mode == new_mode or "000000" in (old_mode, new_mode) or "160000" in (old_mode, new_mode):
        return None
    if "120000" in (old_mode, new_mode):
        return "mode_was_link" if old_mode == "120000" else "mode_now_link"
    if old_oid != new_oid:
        return None
    return "mode_runnable" if new_mode == "100755" else "mode_not_runnable"


def _records(stats: str) -> tuple[list[tuple], deque]:
    """git's raw records as (old name, new name, old id, new id, status, old mode, new mode), and the rest."""
    records = deque(stats.split("\0")[:-1])
    found = []
    while records and records[0].startswith(":"):
        old_mode, new_mode, old, new, status = records.popleft()[1:].split()
        name = records.popleft()
        now = records.popleft() if status.startswith("R") else name
        found.append((name, now, old, new, status[0], old_mode, new_mode))
    return found, records


def _take(files: dict, pairs: dict, file: str, status: str, old: str, new: str) -> None:
    """Put one changed file among those to diff: a renamed one by its two contents, where they differ."""
    if status != "R":
        files[file] = status
    elif old != new:
        pairs[file] = old, new


def _select(
    repo: str, diff: tuple[str, ...], result: Changes
) -> tuple[dict[str, str], list[tuple[str, str]], dict[str, tuple[str, str]]]:
    """The files to diff, every changed file in the order of a whole diff, each with its status, and by new
    name the two blob ids of each renamed file that is to be diffed.

    The raw records give blob ids, then numstat gives binary flags in the same order. A file git takes to
    be renamed is one record: it is diffed with itself under its old name.
    """
    stats = git_names(repo, *diff, "-M", "--raw", "--no-abbrev", "--numstat", "-z", "--")
    if stats is None:
        raise InspectionError("git diff could not list changed files.")
    found, records = _records(stats)
    blobs = {}
    objects = set()
    for name, file, old, new, status, old_mode, new_mode in found:
        blobs[file] = name, old, new, status, old_mode, new_mode
        if any(n == ".gitattributes" or n.endswith("/.gitattributes") for n in (name, file)):
            result.attributes_changed = True
        if not file.endswith(".py"):
            for mode, oid in ((old_mode, old), (new_mode, new)):
                # Absent sides and submodule commits have no blob to measure.
                if mode not in ("000000", "160000"):
                    objects.add(oid)
    sizes = _sizes(repo, objects)
    files, listed, pairs = {}, [], {}
    unpaired = False
    while records:
        added, _, file = records.popleft().split("\t", 2)
        if not file:  # a rename: the two names follow
            records.popleft()
            file = records.popleft()
        name, old, new, status, old_mode, new_mode = blobs[file]
        renamed = status == "R"
        listed.append((file, status))
        # git pairs any two empty files; with nothing in common, one was deleted and another added.
        if renamed and old == new and old in _EMPTY and name.rsplit("/", 1)[-1] != file.rsplit("/", 1)[-1]:
            unpaired = True
            result.skipped.append({"file": shown(name), "reason": say("empty_deleted"), "kind": "mode"})
            continue
        if status == "D" and old in _EMPTY:
            result.skipped.append({"file": shown(file), "reason": say("empty_deleted"), "kind": "mode"})
            continue
        if renamed:
            result.renamed[shown(file)] = shown(name)
            if old != new:
                result.edited.add(shown(file))

        def skip(reason: str, name: str = shown(file), **kind: str) -> None:
            result.skipped.append({"file": name, "reason": reason, **kind})

        # Gitlink ids are submodule commits, not blobs in this repository.
        if "160000" in (old_mode, new_mode):
            skip("submodule")
            continue
        if mode := _mode_change((old_mode, old), (new_mode, new)):
            skip(say(mode), kind="mode")
            if old == new:
                _take(files, pairs, file, status, old, new)  # nothing but the mode: the patch shows it
                continue
        if added == "-":
            if old != new:
                skip(_binary_skip_reason(repo, old, new))
            continue
        if renamed and old == new:
            continue
        if "120000" == new_mode and old_mode == "000000":
            skip(say("new_link"), kind="mode")
        if file.endswith(".py"):
            _take(files, pairs, file, status, old, new)
            continue
        pattern = next(
            (p for p in _SKIP["patterns"] if fnmatchcase(file, p) or fnmatchcase(file, "*/" + p)), None
        )
        if pattern:
            skip("matches " + pattern)
        elif max(sizes.get(old, 0), sizes.get(new, 0)) > _SKIP["max_bytes"]:
            skip(f"over {_SKIP['max_bytes']} bytes")
        else:
            _take(files, pairs, file, status, old, new)
    if result.renamed or unpaired:
        plain = git_names(repo, *diff, "--name-status", "-z", "--")
        if plain is None:
            raise InspectionError("git diff could not list changed files.")
        parts = deque(plain.split("\0")[:-1])
        listed = []
        while parts:
            status = parts.popleft()
            listed.append((parts.popleft(), status[0]))
    return files, listed, pairs


def _batches(files: dict[str, str], filtered: bool) -> Iterator[tuple[list[str], list[str | bytes]]]:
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
                yield batch, flags + [argument(name) for name in batch]
                batch = []
                length = 0
            batch.append(file)
            length += len(argument(file)) + 3
        yield batch, flags + [argument(name) for name in batch]


def _sections(patch: str) -> list[str]:
    """A patch cut where each file's part starts."""
    return re.split(r"^diff --git ", patch, flags=re.MULTILINE)[1:]


def _patches(
    repo: str, diff: tuple[str, ...], context: str, files: dict[str, str], listed: list[tuple[str, str]]
) -> Iterator[tuple[str, list[tuple[str, str]]]]:
    """git's patch for the files to diff, in one or more runs: the text, and (name, its part) for each file.

    A type change has both a deletion and an addition part.
    """
    filtered = len(files) < len(listed)
    if filtered and any(argument(name) is None for name in files):
        # A name that cannot be an argument: ask for every file and keep the parts of those wanted.
        patch = git(repo, *diff, context, "--submodule=short", "--")
        runs = [([name for name, _ in listed], dict(listed), patch)]
    else:
        runs = ((batch, files, git(repo, *diff, context, *args)) for batch, args in _batches(files, filtered))
    for batch, statuses, patch in runs:
        if not patch:
            raise InspectionError(f"git diff returned no patch for {printable(shown(batch[0]))}.")
        sections = iter(_sections(patch))
        parts = []
        for name in batch:
            try:
                section = next(sections)
                if statuses[name] == "T":
                    section += "diff --git " + next(sections)
            except StopIteration as exc:
                raise InspectionError(
                    f"git diff returned an incomplete patch for {printable(shown(name))}."
                ) from exc
            if name in files:
                parts.append((name, section))
        yield patch if len(parts) == len(batch) else "".join("diff --git " + s for _, s in parts), parts


def _renamed_patches(
    repo: str, diff: tuple[str, ...], context: str, pairs: dict[str, tuple[str, str]], renamed: dict[str, str]
) -> Iterator[tuple[str, list[tuple[str, str]]]]:
    """The patch of each renamed file against what it held under its old name, as _patches gives them."""
    # The two blobs are compared, so the sides of the diff are left out of the command.
    plain = diff[: diff.index("--no-ext-diff")] + ("--no-ext-diff", "--no-textconv")
    for file, (old, new) in pairs.items():
        patch = git(repo, *plain, context, old, new, "--")
        if patch is None:
            raise InspectionError(f"git diff returned no patch for {printable(shown(file))}.")
        was, now = renamed[shown(file)], shown(file)
        at = patch.find("\n@@ ")
        hunks = patch[at + 1 :] if at >= 0 else ""
        section = f"a/{was} b/{now}\nrename from {was}\nrename to {now}\n"
        section += f"--- a/{was}\n+++ b/{now}\n{hunks}"
        yield "diff --git " + section, [(file, section)]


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


class _Side:
    """One side's definitions, asked about hunk by hunk in line order."""

    def __init__(self, found: list[Definition]):
        self.found = found
        self.lines = [d.line for d in found]
        self.holders = Holders()
        self.added = 0

    def starting(self, lo: int, hi: int) -> Definition | None:
        """The first definition whose line is one of these."""
        at = bisect_left(self.lines, lo)
        return self.found[at] if at < len(self.found) and self.lines[at] <= hi else None

    def holding(self, lo: int, hi: int) -> Definition | None:
        """The innermost definition that starts before these lines and reaches past them."""
        while self.added < len(self.found) and self.lines[self.added] < lo:
            self.holders.add(self.found[self.added])
            self.added += 1
        return self.holders.reaching(hi)


def _definition_name(sides: tuple[_Side, _Side], hunk: tuple) -> str | None:
    """The name of one hunk, from a definition line only: one among its lines, else one that holds them."""
    for side, span in ((sides[1], hunk[1]), (sides[0], hunk[0])):
        if span and (inside := side.starting(*span)):
            return inside.name
    side = 1 if hunk[1] else 0
    holder = sides[side].holding(*hunk[side])
    return holder.name if holder else None


def _removed(found: tuple, names: list, spans: list, texts: tuple[str, str]) -> list[Definition]:
    """Functions whose every line the change took out, whatever new one stands in their place.

    One whose code a new function carries on under another name was renamed, not removed.
    """
    lines = [text.splitlines() for text in texts]
    taken = bytearray(len(lines[0]) + 1)
    for lo, hi in spans:
        hi = min(hi, len(lines[0]))
        taken[lo : hi + 1] = b"\x01" * max(hi + 1 - lo, 0)
    # How many lines up to each one the change kept and that say something. A diff may keep a closing
    # bracket, which the next function's end matches.
    kept = list(
        accumulate(
            (not taken[n] and bool(line.strip(" \t)}];,")) for n, line in enumerate(lines[0], 1)), initial=0
        )
    )
    gone = [
        d
        for d in found[0]
        if d.kind == "function" and d.name not in names[1] and kept[d.end] == kept[d.line - 1]
    ]
    if not gone:
        return []
    left = _COMPARED_LINES

    def code(side: int, d: Definition) -> list[str] | None:
        nonlocal left
        left -= d.end - d.line + 1
        if left < 0:
            return None
        short = d.name.rsplit(".", 1)[-1]
        return [t for t in tokens("\n".join(lines[side][d.line - 1 : d.end])) if t != short]

    added = [code(1, d) for d in found[1] if d.kind == "function" and d.name not in names[0]]
    added = [(new, Counter(new)) for new in added if new is not None]
    same = {tuple(new) for new, _ in added}
    work = _COMPARED_TOKENS

    def carried(old: list[str] | None) -> bool:
        nonlocal work
        if old is None:
            return False
        if tuple(old) in same:
            return True
        counts = Counter(old)
        for new, others in added:
            # Neither the sizes nor the words shared allow this much in common.
            total = len(old) + len(new)
            if 2 * min(len(old), len(new)) < _CARRIED * total or 2 * sum((counts & others).values()) < (
                _CARRIED * total
            ):
                continue
            work -= len(old) * len(new)
            if work < 0:
                return False
            if SequenceMatcher(None, old, new, autojunk=False).ratio() >= _CARRIED:
                return True
        return False

    return [d for d in gone if not carried(code(0, d))]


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
    if hunks and (why := next((w for side in (0, 1) if (w := unread(read(side, file), file))), None)):
        result.unread.append({"file": file, "reason": why})
    was = result.path(file, 0)
    if file.endswith(".py") and was.endswith(".py"):
        ranges = result.python.setdefault(file, {"old": [], "new": []})
        for hunk in hunks:
            for side, span in zip(("old", "new"), hunk, strict=True):
                if span:
                    ranges[side].append(span)
        return
    if not hunks:
        return
    found = tuple(definitions(read(side, file), result.path(file, side)) for side in (0, 1))
    names = [{d.name for d in side} for side in found]
    sides_found = _Side(found[0]), _Side(found[1])
    groups: dict = {}
    loose: list[tuple] = []
    for old, new, places in found_hunks:
        hunk = old, new
        name = _definition_name(sides_found, hunk)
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
        files, listed, pairs = _select(repo, diff, result)

        def read(side: int, file: str) -> str:
            return read_source(repo, (base, head)[side], result.path(file, side)) or ""

        context = "-U5" if show_diff else "-U0"
        plain = _patches(repo, diff, context, files, listed)
        for patch, parts in chain(plain, _renamed_patches(repo, diff, context, pairs, result.renamed)):
            if show_diff:
                result.patch += patch
                continue
            for file, section in parts:
                _collect(result, shown(file), section, read)
    if isinstance(repo, Store):
        record = info(repo)
        result.skipped += left_out_rows(record)
        result.line_endings_only = record["line_endings_only"]
    for region in result.regions:
        if old := result.renamed.get(region["file"]):
            region["renamed_from"] = old
    result.regions.sort(
        key=lambda r: (r["file"], min(lines[0][0] for lines in (r["old"], r["new"]) if lines))
    )
    return result
