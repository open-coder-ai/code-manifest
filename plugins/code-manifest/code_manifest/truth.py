"""What save reads out of the two versions so that the page says no more than they show."""

from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher

from .changes import Changes
from .defs import Definition, definitions, language_of
from .ids import norm_file, read_source
from .impact import entry_identity
from .missed import unnamed
from .pagelinks import ours, without_links
from .pairing import code_lines, expression, local_names, places, still_at, substantial
from .settings import BLOCKS, LINES, bare, is_settings, list_item, proves_little, ranked_key

# Fields only save writes; a draft that holds one loses it.
_ITEM_FIELDS = ("found", "aliases", "moved", "held", "replaced")
_RULE_FIELDS = ("renamed", "not_function", "minor", "settings")  # renamed: of reports up to 0.5.3
_VERSION = re.compile(r"\d+(?:\.\d+)+")
# A line that gives a value to one of NAMES: an assignment, or one step up or down.
_SETS = (
    r"(?<![\w.>])(?:NAMES)\s*(?:\+\+|--|(?:[+\-*/%&|^]|<<|>>|:|\?\?|\|\||&&)?=(?![=>]))"
    r"|(?:\+\+|--)\s*(?:NAMES)\b"
)


def _items(rule: dict):
    """(is before, kind, item) of every listed condition and outcome of a rule."""
    for before, body in ((False, rule), (True, rule.get("before") or {})):
        if isinstance(body, dict):
            for kind in ("decisions", "outcomes"):
                for item in body.get(kind) or []:
                    if isinstance(item, dict):
                        yield before, kind, item


def strip_floor_fields(report: dict) -> None:
    """Take out of a draft every field that is save's to write, and every address it gives.

    repo and page.header_link stay until mark, which keeps only what the program can make itself.
    """
    report.pop("unnamed", None)
    for key, value in list(report.items()):
        if key not in ("repo", "page"):
            report[key] = without_links(value)
    for rule in report.get("rules") or []:
        if isinstance(rule, dict):
            for key in _RULE_FIELDS:
                rule.pop(key, None)
            for _, _, item in _items(rule):
                for key in _ITEM_FIELDS:
                    item.pop(key, None)


class _Versions:
    """The two versions of each file, read once, a renamed file under both its names."""

    def __init__(self, repo: str, base: str, head: str, renamed: dict[str, str], changes: Changes):
        self.repo, self.commits = repo, (base, head)
        self.old_names = renamed
        self.new_names = {old: new for new, old in renamed.items()}
        self.texts: dict = {}
        self.held: dict = {}
        self.tokens: dict = {}
        self.swaps: dict = {}
        self.written: dict = {}
        # By side, the changed lines of every file: removed ones at base, added ones at head.
        self.changed: tuple[dict, dict] = ({}, {})
        self.regions = {(r["file"], r["name"]): r for r in changes.regions}
        for file, sides in [*changes.python.items(), *((r["file"], r) for r in changes.regions)]:
            for side, name in enumerate(("old", "new")):
                self.changed[side].setdefault(self.path(file, side), []).extend(sides[name])

    def path(self, file: str, side: int) -> str:
        """The name the file of an entry has on a side."""
        return (self.new_names if side else self.old_names).get(file, file)

    def text(self, side: int, file: str) -> str:
        """The file at base (side 0) or head (side 1)."""
        if (side, file) not in self.texts:
            self.texts[side, file] = read_source(self.repo, self.commits[side], file) or ""
        return self.texts[side, file]


def _replaced(versions: _Versions, file: str, lo: int, hi: int) -> bool:
    """True when new lines stand where some of the old lines lo to hi stood: what they did may still be done."""
    if file not in versions.swaps:
        lines = [versions.text(side, versions.path(file, side)).splitlines() for side in (0, 1)]
        found = SequenceMatcher(None, *lines, autojunk=False).get_opcodes()
        versions.swaps[file] = [(i1 + 1, i2) for tag, i1, i2, _, _ in found if tag == "replace"]
    return any(first <= hi and last >= lo for first, last in versions.swaps[file])


def _holding(versions: _Versions, side: int, part: list[str], loose: bool) -> dict[tuple, list[int]]:
    """By (head file, definition name), the lines at which the changed files of a side hold part."""
    found: dict[tuple, list[int]] = {}
    for file in {versions.path(f, 1) for changed in versions.changed for f in changed}:
        theirs = versions.path(file, side)
        for at in places(_lines_of(versions, side, theirs, loose), part):
            if holder := _holder(versions, side, theirs, at):
                found.setdefault((file, holder.name), []).append(at)
    return found


def _moved(versions: _Versions, side: int, part: list[str], not_in: tuple, loose: bool) -> dict | None:
    """Where part went to (side 1) or came from (side 0), outside the definition not_in names.

    A place counts when it holds part more often on that side than on the other. Old code is named only
    when no more places gained it than lost it: past that, where a new one came from cannot be told.
    Several places are all named. The answer is a citation of the first, with all their names.
    """
    if not substantial(part):
        return None
    sides = [_holding(versions, s, part, loose) for s in (0, 1)]
    more = [{key: len(at) - len(sides[1 - s].get(key, ())) for key, at in sides[s].items()} for s in (0, 1)]
    if not side and sum(n for n in more[1].values() if n > 0) > sum(n for n in more[0].values() if n > 0):
        return None
    skip = (versions.path(not_in[0], 1), not_in[1])
    # Lines the diff leaves alone have not moved, whatever definition they are read as part of.
    shifted = [(s, key[0], at) for s in (0, 1) for key, n in more[s].items() if n > 0 for at in sides[s][key]]
    if not any(
        lo <= at <= hi
        for s, file, at in shifted
        for lo, hi in versions.changed[s].get(versions.path(file, s), ())
    ):
        return None
    keys = sorted(
        (key for key, n in more[side].items() if n > 0 and key != skip),
        key=lambda key: (key[0], sides[side][key][0]),
    )
    if not keys:
        return None
    file, name = keys[0]
    *others, last = list(dict.fromkeys(n for _, n in keys))
    return {
        "file": versions.path(file, side),
        "start_line": sides[side][keys[0]][0],
        "commit": versions.commits[side],
        "function": name,
        "names": f"{', '.join(others)} and {last}" if others else last,
    }


def _function_at(versions: _Versions, side: int, file: str, line: int) -> tuple[str, int]:
    """(name, first line) of the function holding line; with none read, the nearest line at the margin."""
    if holder := _holder(versions, side, file, line):
        return holder.name, holder.line
    text = versions.text(side, file).splitlines()
    for n in range(min(line, len(text)), 0, -1):
        if text[n - 1][:1].isalpha():
            return " ".join(text[n - 1].split()), n
    return "", 1


def _set_above(versions: _Versions, side: int, file: str, line: int, part: list[str]) -> dict[str, list]:
    """By name that line uses, the last line above it, in its function, that gives the name a value."""
    start = _function_at(versions, side, file, line)[1]
    text = versions.text(side, file).splitlines()
    here = text[line - 1] if 0 < line <= len(text) else ""
    names = {t for i, t in enumerate(part) if t.isidentifier() and part[i - 1 : i] not in (["."], ["->"])}
    found = {}
    for name in names:
        sets = re.compile(_SETS.replace("NAMES", re.escape(name)))
        if sets.search(here):
            continue
        for row in reversed(text[start : line - 1]):
            if sets.search(row) and (code := code_lines(row)[0]):
                found[name] = code
                break
    return found


def _mark_item(versions: _Versions, before: bool, kind: str, item: dict) -> None:
    """Say on a listed line where the other version holds the same code, and what its local names stand for."""
    c = item.get("citation")
    if not c:
        return
    side, file = 0 if before else 1, norm_file(c["file"])
    text = versions.text(side, file)
    loose = kind == "outcomes"
    here = _lines_of(versions, side, file, loose)
    lo, hi = c["start_line"], c.get("end_line", c["start_line"])
    if kind == "decisions":
        part = expression(item["condition"])
        holder = _holder(versions, side, file, lo)
        first = holder.line if holder else lo
        if not before and (names := local_names(item["condition"], text.splitlines()[first - 1 : lo])):
            item["aliases"] = names
    else:
        part = [t for line in here[lo - 1 : hi] for t in line]
        if len(part) < 3:
            return
    other = versions.path(file, 1 - side)
    there = _lines_of(versions, 1 - side, other, loose)
    if kind == "outcomes" and (mine := _holder(versions, side, file, lo)):
        # Within one name: the same line in another function says nothing about this one.
        named = [d for d in _definitions(versions, 1 - side, other) if d.name == mine.name]
        if named:
            here = _only(here, [d for d in _definitions(versions, side, file) if d.name == mine.name])
            there = _only(there, named)
    mine = _holder(versions, side, file, lo)
    line = still_at(part, there, here)
    if line and mine:
        # Where it stands in the definition of the same name is the place to point at.
        named = [d for d in _definitions(versions, 1 - side, other) if d.name == mine.name]
        line = next(iter(places(_only(there, named), part)), line)
    theirs = _holder(versions, 1 - side, other, line) if line else None
    elsewhere = mine and (not line or (theirs and theirs.name != mine.name))
    if elsewhere and (to := _moved(versions, 1 - side, part, (other, mine.name), loose)):
        item["moved"] = to.pop("names")
        item["found"] = to
        return
    # New code whose words stood before is not the same line when a value it uses is set differently
    # at every place the old function held them.
    if line and not before:
        at = next((n for n in places(_lines_of(versions, side, file, loose), part) if lo <= n <= hi), lo)
        name, set_here = _function_at(versions, side, file, at)[0], _set_above(versions, side, file, at, part)
        theirs_at = [
            n
            for n in places(_lines_of(versions, 1 - side, other, loose), part)
            if _function_at(versions, 1 - side, other, n)[0] == name
        ]
        if theirs_at and all(_set_above(versions, 1 - side, other, n, part) != set_here for n in theirs_at):
            return
    if line:
        item["found"] = {"file": other, "start_line": line, "commit": versions.commits[1 - side]}
        if proves_little(file) and all(
            _unchanged(versions, s, name, first, first + hi - lo)
            for s, name, first in ((side, file, lo), (1 - side, other, line))
        ):
            item["held"] = True


def _unchanged(versions: _Versions, side: int, file: str, lo: int, hi: int) -> bool:
    """True when no line of the blocks that hold lines lo to hi changed; False where blocks cannot be read.

    A list item is a block of its own: a step is not changed by the step next to it.
    """
    if language_of(file) not in BLOCKS:
        return False
    text = versions.text(side, file).splitlines()
    spans = [(lo, hi)]
    for n in range(lo, hi + 1):
        if language_of(file) == "yaml" and (item := list_item(text, n)):
            spans.append(item)
        elif holder := _holder(versions, side, file, n):
            spans.append((holder.line, holder.end))
    changed = versions.changed[side].get(file, ())
    return not any(start <= last and end >= first for first, last in spans for start, end in changed)


def _changed_keys(versions: _Versions, side: int, file: str, region: dict) -> list[tuple]:
    """(rank, kind, key, value, line number, line) of each listed key a region changed on one side.

    A line the file's changed lines of the other side also hold only changed its place or indent.
    """
    lines = [versions.text(s, versions.path(file, s)).splitlines() for s in (0, 1)]
    elsewhere = {
        bare(lines[1 - side][n - 1])
        for lo, hi in versions.changed[1 - side].get(versions.path(file, 1 - side), ())
        for n in range(lo, min(hi, len(lines[1 - side])) + 1)
    }
    return [
        (*found, n, bare(lines[side][n - 1]).removeprefix("- "))
        for lo, hi in region[("old", "new")[side]]
        for n in range(lo, min(hi, len(lines[side])) + 1)
        if bare(lines[side][n - 1]) not in elsewhere and (found := ranked_key(lines[side], n))
    ]


def _settings(versions: _Versions, file: str, name: str, version_only: bool) -> list[dict]:
    """The changed lines of an entry's region that set a listed key, the highest ranked first."""
    region = versions.regions.get((file, name))
    if not region or not is_settings(file):
        return []
    old, new = (
        [f for f in _changed_keys(versions, side, file, region) if not (version_only and f[2] == "version")]
        for side in (0, 1)
    )
    found, old_file = [], versions.path(file, 0)
    for rank, kind, key, value, n, line in new:
        was = next((o for o in old if o[2] == key and key and o[3] and value), None)
        item = {"kind": kind, "group": rank, "now": line, "citation": _cite_line(versions, 1, file, n)}
        if was:
            old.remove(was)
            item["was"] = was[5]
        found.append((rank, item))
    found += [
        (
            o[0],
            {"kind": o[1], "group": o[0], "was": o[5], "citation": _cite_line(versions, 0, old_file, o[4])},
        )
        for o in old
    ]
    return [item for _, item in sorted(found, key=lambda f: f[0])[:LINES]]


def _cite_line(versions: _Versions, side: int, file: str, line: int) -> dict:
    """A citation of one line at one side."""
    return {"file": file, "start_line": line, "commit": versions.commits[side]}


def _rewritten(versions: _Versions, file: str, lo: int, hi: int) -> bool:
    """True when the diff added or edited any of the new lines lo to hi, an indent too."""
    if file not in versions.written:
        lines = [versions.text(side, versions.path(file, side)).splitlines() for side in (0, 1)]
        found = SequenceMatcher(None, *lines, autojunk=False).get_opcodes()
        versions.written[file] = [(j1 + 1, j2) for tag, _, _, j1, j2 in found if tag in ("replace", "insert")]
    return any(first <= hi and last >= lo for first, last in versions.written[file])


def _mark_replaced(versions: _Versions, before: bool, item: dict) -> None:
    """Say whether the diff touched a line.

    Of an old one: new lines stand where it stood. Of a new one the old version also holds: the diff wrote
    it. A "no" is kept only for a line that was also found.
    """
    if c := item.get("citation"):
        lo, file = c["start_line"], norm_file(c["file"])
        hi = c.get("end_line", lo)
        if before:
            swapped = _replaced(versions, file, lo, hi)
            if swapped or "found" in item:
                item["replaced"] = swapped
        elif "found" in item:
            item["replaced"] = _rewritten(versions, file, lo, hi)


def _only(lines: list[list[str]], held: list[Definition]) -> list[list[str]]:
    """The lines of these definitions, the rest emptied so that each keeps its number."""
    return [line if any(d.line <= n <= d.end for d in held) else [] for n, line in enumerate(lines, 1)]


def _definitions(versions: _Versions, side: int, file: str) -> list[Definition]:
    """The definitions of a file on a side, read once."""
    if (side, file) not in versions.held:
        versions.held[side, file] = definitions(versions.text(side, file), file)
    return versions.held[side, file]


def _lines_of(versions: _Versions, side: int, file: str, loose: bool) -> list[list[str]]:
    """The code lines of a file on a side, read once. Not to be changed in place."""
    if (side, file, loose) not in versions.tokens:
        versions.tokens[side, file, loose] = code_lines(versions.text(side, file), loose)
    return versions.tokens[side, file, loose]


def _holder(versions: _Versions, side: int, file: str, line: int) -> Definition | None:
    """The innermost definition that holds a line."""
    held = [d for d in _definitions(versions, side, file) if d.line <= line <= d.end]
    return max(held, key=lambda d: d.line, default=None)


def _defined(versions: _Versions, side: int, file: str) -> dict[str, str]:
    """By name, the kind of each definition of a file on a side."""
    path = versions.path(file, side)
    return {d.name: d.kind for d in definitions(versions.text(side, path), path)}


def _mark_rule(versions: _Versions, rule: dict) -> None:
    """Set what the two versions say of an entry: renamed, still defined, or removed and not a function."""
    ident = entry_identity(rule.get("entry_point") or "")
    cited = next((c["citation"] for _, _, c in _items(rule) if c.get("citation")), None)
    file = ident[0] if ident else norm_file(cited["file"]) if cited else None
    if file is None:
        return
    # An entry that names a renamed file by its old name is of the file under its new one.
    file = versions.new_names.get(file, file)
    if _version_only(versions, file):
        rule["minor"] = "version"
    name = ident[1] if ident else ""
    if found := _settings(versions, file, name, rule.get("minor") == "version"):
        rule["settings"] = found
    old, new = _defined(versions, 0, file), _defined(versions, 1, file)
    # "Added" and "Removed" only when the name is missing on the other side.
    if rule.get("status") in ("new", "missing") and name in old and name in new:
        rule["status"] = "changed"
        rule.pop("status_label", None)
    if rule.get("status") == "missing" and old.get(name) != "function":
        rule["not_function"] = True


def _version_only(versions: _Versions, file: str) -> bool:
    """True when the file's changed lines differ in version numbers alone."""
    sides = []
    for side in (0, 1):
        name = versions.path(file, side)
        lines = versions.text(side, name).splitlines()
        spans = sorted(versions.changed[side].get(name, []))
        sides.append([lines[n - 1] for lo, hi in spans for n in range(lo, min(hi, len(lines)) + 1)])
    old, new = sides
    if not old or len(old) != len(new):
        return False
    return all(
        a != b and _VERSION.search(a) and _VERSION.sub("", a) == _VERSION.sub("", b)
        for a, b in zip(*sides, strict=True)
    )


def _conditions_differ(rule: dict) -> bool:
    """True when the quoted conditions before and now are not the same words, whatever their spacing.

    A line quoted on one side only that the other version holds untouched is not a difference.
    """
    sides = [(rule.get("before") or {}).get("decisions") or [], rule.get("decisions") or []]
    words = [[tuple(expression(d.get("condition") or "")) for d in side] for side in sides]
    for side, (mine, theirs) in enumerate((words, words[::-1])):
        spare = Counter(theirs)
        for item, said in zip(sides[side], mine, strict=True):
            if spare[said]:
                spare[said] -= 1
            elif "found" not in item or item.get("replaced") is not False:
                return True
    return False


def mark(report: dict, repo: str, base: str, head: str, changes: Changes) -> None:
    """Add to a checked report what the page needs from the two versions."""
    versions = _Versions(repo, base, head, changes.renamed, changes)
    for rule in report.get("rules") or []:
        _mark_rule(versions, rule)
        for before, kind, item in _items(rule):
            _mark_item(versions, before, kind, item)
            _mark_replaced(versions, before, item)
        if rule.get("behaviour") == "unchanged" and _conditions_differ(rule):
            rule["behaviour"] = "changed"
    ours(report, repo, base, head)
    if found := unnamed(report, repo, base, head, changes):
        report["unnamed"] = found
