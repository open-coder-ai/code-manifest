"""What save reads out of the two versions so that the page says no more than they show."""

from __future__ import annotations

from .changes import Changes
from .defs import Definition, definitions
from .ids import norm_file, read_source
from .impact import entry_identity
from .pairing import code_lines, expression, local_names, places, still_at

# Fields only save writes; a draft that holds one loses it.
_ITEM_FIELDS = ("found", "aliases")
_RULE_FIELDS = ("renamed", "not_function")


def _items(rule: dict):
    """(is before, kind, item) of every listed condition and outcome of a rule."""
    for before, body in ((False, rule), (True, rule.get("before") or {})):
        if isinstance(body, dict):
            for kind in ("decisions", "outcomes"):
                for item in body.get(kind) or []:
                    if isinstance(item, dict):
                        yield before, kind, item


def strip_floor_fields(report: dict) -> None:
    """Take out of a draft every field that is save's to write."""
    for rule in report.get("rules") or []:
        if isinstance(rule, dict):
            for key in _RULE_FIELDS:
                rule.pop(key, None)
            for _, _, item in _items(rule):
                for key in _ITEM_FIELDS:
                    item.pop(key, None)


class _Versions:
    """The two versions of each file, read once, a renamed file under both its names."""

    def __init__(self, repo: str, base: str, head: str, renamed: dict[str, str]):
        self.repo, self.commits = repo, (base, head)
        self.old_names = renamed
        self.new_names = {old: new for new, old in renamed.items()}
        self.texts: dict = {}

    def path(self, file: str, side: int) -> str:
        """The name the file of an entry has on a side."""
        return (self.new_names if side else self.old_names).get(file, file)

    def text(self, side: int, file: str) -> str:
        """The file at base (side 0) or head (side 1)."""
        if (side, file) not in self.texts:
            self.texts[side, file] = read_source(self.repo, self.commits[side], file) or ""
        return self.texts[side, file]


def _mark_item(versions: _Versions, before: bool, kind: str, item: dict) -> None:
    """Say on a listed line where the other version holds the same code, and what its local names stand for."""
    c = item.get("citation")
    if not c:
        return
    side, file = 0 if before else 1, norm_file(c["file"])
    text = versions.text(side, file)
    here = code_lines(text)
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
    there = code_lines(versions.text(1 - side, other))
    if kind == "outcomes" and (mine := _holder(versions, side, file, lo)):
        # Within one name: the same line in another function says nothing about this one.
        named = [d for d in _definitions(versions, 1 - side, other) if d.name == mine.name]
        if named:
            here = _only(here, [d for d in _definitions(versions, side, file) if d.name == mine.name])
            there = _only(there, named)
    if line := still_at(part, there, here):
        # Where it stands in the definition of the same name is the place to point at.
        if mine := _holder(versions, side, file, lo):
            named = [d for d in _definitions(versions, 1 - side, other) if d.name == mine.name]
            line = next(iter(places(_only(there, named), part)), line)
        item["found"] = {"file": other, "start_line": line, "commit": versions.commits[1 - side]}


def _only(lines: list[list[str]], held: list[Definition]) -> list[list[str]]:
    """The lines of these definitions, the rest emptied so that each keeps its number."""
    return [line if any(d.line <= n <= d.end for d in held) else [] for n, line in enumerate(lines, 1)]


def _definitions(versions: _Versions, side: int, file: str) -> list[Definition]:
    return definitions(versions.text(side, file), file)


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
    if file in versions.old_names:
        rule["renamed"] = {"from": versions.old_names[file]}
    elif file in versions.new_names:
        rule["renamed"] = {"to": versions.new_names[file]}
    name = ident[1] if ident else ""
    old, new = _defined(versions, 0, file), _defined(versions, 1, file)
    # "Added" and "Removed" only when the name is missing on the other side.
    if rule.get("status") in ("new", "missing") and name in old and name in new:
        rule["status"] = "changed"
        rule.pop("status_label", None)
    if rule.get("status") == "missing" and old.get(name) != "function":
        rule["not_function"] = True


def mark(report: dict, repo: str, base: str, head: str, changes: Changes) -> None:
    """Add to a checked report what the page needs from the two versions."""
    versions = _Versions(repo, base, head, changes.renamed)
    for rule in report.get("rules") or []:
        _mark_rule(versions, rule)
        for before, kind, item in _items(rule):
            _mark_item(versions, before, kind, item)
