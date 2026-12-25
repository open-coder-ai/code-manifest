"""Floor check: the functions and regions a diff range changes, so the explainer cannot skip one."""

from __future__ import annotations

from collections.abc import Iterable

from .changes import Changes, inspect_range, overlaps
from .ids import norm_file, read_source
from .impact_names import parse_functions
from .pyparse import parse
from .text import say


def split_range(range_: str) -> tuple[str, str] | None:
    """(base, head) of A..B; None when the range is not of that form."""
    base, sep, head = range_.partition("..")
    return (base, head or "HEAD") if sep and base else None


def changed_lines(repo: str, base: str, head: str) -> dict[str, dict[str, list[tuple[int, int]]]]:
    """Per python file, the changed line ranges on the old side and the new side."""
    return inspect_range(repo, base, head).python


def changed_functions(repo: str, range_: str, changes: Changes | None = None) -> list[dict]:
    """The functions whose lines the range changes: name, file, change (changed, added, removed)."""
    parts = split_range(range_)
    if parts is None:
        return []
    base, head = parts
    changes = changes or inspect_range(repo, base, head)
    found: dict[tuple[str, str], dict] = {}
    for file, sides in changes.python.items():
        every: dict[str, dict[str, int]] = {}
        for at, (rev, ranges, side) in enumerate(
            ((base, sides["old"], "base"), (head, sides["new"], "head"))
        ):
            lines = every[side] = {}
            for fn in parse_functions(read_source(repo, rev, changes.path(file, at)) or "", file):
                lines.setdefault(fn["name"], fn["line"])
                if any(lo <= fn["end"] and hi >= fn["line"] for lo, hi in ranges):
                    found.setdefault((file, fn["name"]), {"name": fn["name"], "file": file})[side] = fn[
                        "line"
                    ]
        # Lines only added to a function, or only taken out, are on one side: it still stands on both.
        for (of, name), item in found.items():
            for side, lines in every.items():
                if of == file and side not in item and name in lines:
                    item[side] = lines[name]
    out = []
    for item in found.values():
        change = "changed" if "base" in item and "head" in item else "added" if "head" in item else "removed"
        if old := changes.renamed.get(item["file"]):
            item["renamed_from"] = old
        out.append({**item, "change": change})
    return sorted(out, key=lambda i: (i["file"], i["name"]))


def split_entry(entry_point: str, files: Iterable[str] = ()) -> tuple[str, str] | None:
    """(name, file) of an entry point "name (file)", both as written; None when it is not of that form.

    The file is one of files when the entry ends with it. Else it is what the bracket that closes the entry
    holds, so brackets in the name or in a folder's name stay where they are. When that cannot be found (a
    folder with a bracket of one side only), it is what follows the last " (".
    """
    if not entry_point.endswith(")"):
        return None
    slashed = entry_point.replace("\\", "/")
    cited = [len(tail) for f in files if slashed.endswith(tail := " (" + f.replace("\\", "/") + ")")]
    at = len(entry_point) - max(cited) if cited else _opening(entry_point) - 1
    if at < 0 or entry_point[at : at + 2] != " (":
        at = entry_point.rfind(" (")
    file = entry_point[at + 2 : -1]
    return (entry_point[:at], file) if at > 0 and file else None


def _opening(text: str) -> int:
    """Where the bracket opens that the last character of text closes; -1 when none does."""
    depth = 0
    for at in range(len(text) - 1, -1, -1):
        depth += {")": 1, "(": -1}.get(text[at], 0)
        if not depth:
            return at
    return -1


def entry_parts(rule: dict) -> tuple[str, str] | None:
    """(name, file) of a rule's entry point, its citations settling which bracket opens the file."""
    files = [c["file"] for _, c, _, _ in rule_citations(rule) if isinstance(c.get("file"), str)]
    return split_entry(str(rule.get("entry_point") or ""), files)


def entry_identity(rule: dict) -> tuple[str, str] | None:
    """(file, qualified name) that a rule's entry point names; None when it names no file."""
    parts = entry_parts(rule)
    return (norm_file(parts[1]), parts[0]) if parts else None


def rule_citations(rule: dict, path: str = "") -> list[tuple[str, dict, str | None, bool]]:
    """Every citation of a rule and of its before body: (where, citation, quoted condition or None, is_before)."""
    out = []
    for prefix, body, before in ((path, rule, False), (path + ".before", rule.get("before") or {}, True)):
        for kind in ("decisions", "outcomes"):
            for i, item in enumerate(body.get(kind) or []):
                if item.get("citation"):
                    where = prefix + "." + kind + "[" + str(i) + "]"
                    out.append((where, item["citation"], item.get("condition"), before))
    return out


def named_functions(report: dict) -> set[tuple[str, str]]:
    """(file, qualified name) of every function a rule names: its entry point, or a citation in its body or before."""
    named: set[tuple[str, str]] = set()
    for rule in report.get("rules") or []:
        if ident := entry_identity(rule):
            named.add(ident)
        for _, cite, _, _ in rule_citations(rule):
            if cite.get("file") and cite.get("function"):
                named.add((norm_file(cite["file"]), cite["function"]))
    return named


def uncovered(report: dict, changed: list[dict], regions: list[dict] | None = None) -> list[str]:
    """Python needs an exact name, other files need a citation touching a changed line."""
    named = named_functions(report)
    warnings = [
        say("warn_uncovered", name=c["name"], file=c["file"], change=c["change"])
        for c in changed
        if (norm_file(c["file"]), c["name"]) not in named
    ]
    if not regions:
        return warnings
    citations = {}
    for rule in report.get("rules") or []:
        for _, cite, _, before in rule_citations(rule):
            side = "old" if before else "new"
            citations.setdefault(norm_file(cite["file"]), []).append((cite, side))
    for region in regions:
        names = {region["file"], region.get("renamed_from", region["file"])}
        if any(overlaps(region, c, side) for name in names for c, side in citations.get(name, [])):
            continue
        lines = ", ".join(
            f"{label} {lo}-{hi}"
            for side, label in (("old", "base"), ("new", "head"))
            for lo, hi in region[side]
        )
        warnings.append(
            say(
                "warn_uncovered_region",
                file=region["file"],
                change=region["change"],
                name=region["name"],
                lines=lines,
            )
        )
    return warnings


def unparsed_warnings(repo: str, range_: str, changes: Changes | None = None) -> list[str]:
    """Warnings for each changed python file that does not parse at the base or the head commit."""
    parts = split_range(range_)
    if parts is None:
        return []
    base, head = parts
    out = []
    changes = changes or inspect_range(repo, base, head)
    for file in sorted(changes.python):
        for at, (rev, side) in enumerate(((base, "base"), (head, "head"))):
            text = read_source(repo, rev, changes.path(file, at))
            if text is None:
                continue  # the file is absent at this commit
            try:
                parse(text)
            except SyntaxError:
                out.append(say("warn_unparsed", file=file, side=side))
    return out
