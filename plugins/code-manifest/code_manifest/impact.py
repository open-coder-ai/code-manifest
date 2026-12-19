"""Floor check: the functions a diff range changes, so the explainer cannot skip one."""

from __future__ import annotations

import ast
import re

from .ids import git, norm_file
from .text import say

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def split_range(range_: str) -> tuple[str, str] | None:
    """(base, head) of A..B; None when the range is not of that form."""
    base, sep, head = range_.partition("..")
    return (base, head or "HEAD") if sep and base else None


def parse_functions(text: str, file: str) -> list[dict]:
    """Every function and method in a source text: qualified name, file and line span."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    out: list[dict] = []
    _walk(tree.body, "", file, out)
    return out


def _walk(body: list, prefix: str, file: str, out: list[dict]) -> None:
    """Add the defs of a body and of the classes and functions inside it."""
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = prefix + node.name
            # A function's span starts at its first decorator, so a citation may cover the decorators too.
            start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            out.append({"name": name, "file": file, "line": start, "end": node.end_lineno})
            _walk(node.body, name + ".", file, out)
        elif isinstance(node, ast.ClassDef):
            _walk(node.body, prefix + node.name + ".", file, out)


def changed_lines(repo: str, base: str, head: str) -> dict[str, dict[str, list[tuple[int, int]]]]:
    """Per python file, the changed line ranges on the old side and the new side."""
    out: dict[str, dict[str, list[tuple[int, int]]]] = {}
    old = new = ""
    diff = git(repo, "diff", "-U0", "--no-color", "--no-renames", base, head, "--", "*.py") or ""
    for line in diff.splitlines():
        if line.startswith("--- "):
            old = line[6:] if line.startswith("--- a/") else ""
        elif line.startswith("+++ "):
            new = line[6:] if line.startswith("+++ b/") else ""
        elif m := _HUNK.match(line):
            a, b, c, d = int(m[1]), int(m[2] or 1), int(m[3]), int(m[4] or 1)
            for file, side, lo, n in ((old, "old", a, b), (new, "new", c, d)):
                if file and n:
                    out.setdefault(file, {"old": [], "new": []})[side].append((lo, lo + n - 1))
    return out


def changed_functions(repo: str, range_: str) -> list[dict]:
    """The functions whose lines the range changes: name, file, change (changed, added, removed)."""
    parts = split_range(range_)
    if parts is None:
        return []
    base, head = parts
    found: dict[tuple[str, str], dict] = {}
    for file, sides in changed_lines(repo, base, head).items():
        for rev, ranges, side in ((base, sides["old"], "base"), (head, sides["new"], "head")):
            for fn in parse_functions(git(repo, "show", rev + ":" + file) or "", file):
                if any(lo <= fn["end"] and hi >= fn["line"] for lo, hi in ranges):
                    found.setdefault((file, fn["name"]), {"name": fn["name"], "file": file})[side] = fn[
                        "line"
                    ]
    out = []
    for item in found.values():
        change = "changed" if "base" in item and "head" in item else "added" if "head" in item else "removed"
        out.append({**item, "change": change})
    return sorted(out, key=lambda i: (i["file"], i["name"]))


def entry_identity(entry_point: str) -> tuple[str, str] | None:
    """(file, qualified name) that an entry point of the form "name (file)" names; None otherwise."""
    name, sep, rest = entry_point.rpartition(" (")
    return (norm_file(rest[:-1]), name) if sep and rest.endswith(")") and name else None


def named_functions(report: dict) -> set[tuple[str, str]]:
    """(file, qualified name) of every function a rule names: its entry point, or a citation in its body or before."""
    named: set[tuple[str, str]] = set()
    for rule in report.get("rules") or []:
        if ident := entry_identity(rule.get("entry_point") or ""):
            named.add(ident)
        for body in (rule, rule.get("before") or {}):
            for kind in ("decisions", "outcomes"):
                for item in body.get(kind) or []:
                    cite = item.get("citation") or {}
                    if cite.get("file") and cite.get("function"):
                        named.add((norm_file(cite["file"]), cite["function"]))
    return named


def uncovered(report: dict, changed: list[dict]) -> list[str]:
    """Warnings for changed functions that no rule names by file and qualified name (an exact match)."""
    named = named_functions(report)
    return [
        say("warn_uncovered", name=c["name"], file=c["file"], change=c["change"])
        for c in changed
        if (norm_file(c["file"]), c["name"]) not in named
    ]


def unparsed_warnings(repo: str, range_: str) -> list[str]:
    """Warnings for each changed python file that does not parse at the base or the head commit."""
    parts = split_range(range_)
    if parts is None:
        return []
    base, head = parts
    out = []
    for file in sorted(changed_lines(repo, base, head)):
        for rev, side in ((base, "base"), (head, "head")):
            text = git(repo, "show", rev + ":" + file)
            if text is None:
                continue  # the file is absent at this commit
            try:
                ast.parse(text)
            except SyntaxError:
                out.append(say("warn_unparsed", file=file, side=side))
    return out
