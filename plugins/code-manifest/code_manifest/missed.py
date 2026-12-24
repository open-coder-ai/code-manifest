"""What the program saw changed and no entry of the report names."""

from __future__ import annotations

import ast
import textwrap
from collections import Counter
from collections.abc import Iterator

from .changes import Changes, overlaps
from .ids import norm_file, read_source
from .impact import named_functions, rule_citations
from .pyparse import parse

_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)
_BLOCKS = frozenset(("orelse", "finalbody", "handlers", "cases"))
# The most old lines times new lines of one changed place in which an edited line is listed once.
_EDIT = 400


def _functions(text: str) -> dict[str, list[tuple[int, int, str]]]:
    """By qualified name, (first line, last line, what it does) of each function; empty when unreadable."""
    try:
        tree = parse(text)
    except SyntaxError:
        return {}
    found: dict[str, list[tuple[int, int, str]]] = {}
    pending = [(tree.body, "")]
    while pending:
        body, prefix = pending.pop()
        for node in body:
            if isinstance(node, (*_DEFS, ast.ClassDef)):
                name = prefix + node.name
                if isinstance(node, _DEFS):
                    start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                    found.setdefault(name, []).append((start, node.end_lineno, ast.dump(node)))
                pending.append((node.body, name + "."))
            else:
                for block in ("body", "orelse", "finalbody", "handlers", "cases"):
                    if inner := getattr(node, block, None):
                        pending.append((inner, prefix))
    return found


def _head(node: ast.AST) -> str:
    """What a statement says, without the statements inside it, which stand for themselves."""
    said = [type(node).__name__]
    for name, value in ast.iter_fields(node):
        if name != "body" and name not in _BLOCKS:
            values = value if isinstance(value, list) else [value]
            said.append(
                name + "=" + ",".join(ast.dump(v) if isinstance(v, ast.AST) else repr(v) for v in values)
            )
    return " ".join(said)


def _statements(text: str) -> list[tuple[int, int, str]] | None:
    """(first line, last line, what it says) of each statement outside every function; None when unreadable.

    A statement that holds others says its first lines alone. Each imported name stands for itself, so that
    imports merged or wrapped say nothing new. A docstring says nothing.
    """
    try:
        tree = parse(text)
    except SyntaxError:
        return None
    found, pending = [], [tree]
    while pending:
        node = pending.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, _DEFS):
                continue
            if isinstance(child, (ast.Import, ast.ImportFrom)):
                source = f"from {child.level} {child.module} " if isinstance(child, ast.ImportFrom) else ""
                found += [
                    (a.lineno, a.end_lineno, f"{source}import {a.name} {a.asname}") for a in child.names
                ]
                continue
            if isinstance(child, ast.Expr) and isinstance(getattr(child.value, "value", None), str):
                continue
            if body := getattr(child, "body", None):
                start = min([child.lineno, *(d.lineno for d in getattr(child, "decorator_list", []))])
                found.append((start, max(child.lineno, body[0].lineno - 1), _head(child)))
            elif isinstance(child, (ast.stmt, ast.match_case)):
                found.append((getattr(child, "lineno", 0), getattr(child, "end_lineno", 0), ast.dump(child)))
            pending.append(child)
    return found


def _innermost(spans: list[tuple[int, int, object]]) -> dict[int, object]:
    """By line, what the narrowest span holding it carries; the first given wins among equally narrow ones."""
    out: dict[int, object] = {}
    after: dict[int, int] = {}  # from a taken line, towards the next one that is free

    def free(n: int) -> int:
        while n in after:
            after[n] = after.get(after[n], after[n])
            n = after[n]
        return n

    for lo, hi, carried in sorted(spans, key=lambda s: s[1] - s[0]):
        n = free(lo)
        while n <= hi:
            out[n], after[n] = carried, n + 1
            n = free(n + 1)
    return out


def _lost(held: list, other: list) -> set[int]:
    """The lines whose innermost statements say something the other version says less often."""
    there = Counter(said for *_, said in other)
    here = Counter(said for *_, said in held)
    spans = [(lo, hi, here[said] > there[said]) for lo, hi, said in held]
    # Among statements sharing a line, one that says more is heard.
    return {n for n, new in _innermost(sorted(spans, key=lambda s: not s[2])).items() if new}


def _code(row: str) -> bool:
    return bool(row.strip()) and not row.lstrip().startswith("#")


def _changed(spans: list) -> set[int]:
    return {n for lo, hi in spans for n in range(lo, hi + 1)}


def _hunks(changed: list[set[int]], ends: list[int]) -> Iterator[tuple[list[int], list[int]]]:
    """(old lines, new lines) of each place git changed. The lines it left alone pair off in order."""
    at = [1, 1]
    while at[0] <= ends[0] or at[1] <= ends[1]:
        hunk: tuple[list[int], list[int]] = ([], [])
        for side in (0, 1):
            while at[side] in changed[side]:
                hunk[side].append(at[side])
                at[side] += 1
            at[side] += 1
        if hunk[0] or hunk[1]:
            yield hunk


def _runs(lines: list[int], rows: list[str]) -> list[tuple[int, int]]:
    """Line numbers as ranges; blank lines between two do not part them."""
    out: list[tuple[int, int]] = []
    for n in sorted(lines):
        if out and not "".join(rows[out[-1][1] : n - 1]).strip():
            out[-1] = out[-1][0], n
        else:
            out.append((n, n))
    return out


class _Found:
    def __init__(self, report: dict, repo: str, commits: tuple[str, str], changes: Changes):
        self.repo, self.commits, self.changes = repo, commits, changes
        self.named = named_functions(report)
        self.cited: dict[tuple[str, int], list[dict]] = {}
        for rule in report.get("rules") or []:
            for _, c, _, before in rule_citations(rule):
                self.cited.setdefault((norm_file(c["file"]), 0 if before else 1), []).append(c)

    def covered(self, file: str, side: int, lo: int, hi: int) -> bool:
        return any(
            c["start_line"] <= hi and c.get("end_line", c["start_line"]) >= lo
            for c in self.cited.get((file, side), [])
        )

    def cite(self, file: str, side: int, lo: int, hi: int, name: str = "") -> dict:
        out = {"file": file, "start_line": lo, "end_line": hi, "commit": self.commits[side]}
        return out | ({"function": name} if name else {})

    def python(self) -> list[dict]:
        """Changed functions no entry names, and changed lines outside every function no entry cites."""
        functions, lines = [], []
        for file, sides in sorted(self.changes.python.items()):
            texts = [
                read_source(self.repo, c, self.changes.path(file, at)) or ""
                for at, c in enumerate(self.commits)
            ]
            found = [_functions(t) for t in texts]
            spans = [_changed(sides[s]) for s in ("old", "new")]
            functions += self._unnamed_functions(file, found, spans)
            lines += self._loose(file, texts, found, spans)
        return _unmoved(functions) + self._loose_items(lines)

    def _unnamed_functions(self, file: str, found: list, spans: list) -> list[dict]:
        out = []
        own = [self._own(found[s], spans[s]) for s in (0, 1)]
        for name in sorted(own[0] | own[1]):
            there = [name in found[0], name in found[1]]
            if (file, name) in self.named:
                continue
            dumps = [sorted(d for _, _, d in found[s].get(name, [])) for s in (0, 1)]
            if dumps[0] == dumps[1]:
                continue
            side = 1 if there[1] else 0
            change = "changed" if all(there) else "added" if there[1] else "removed"
            where = self.changes.path(file, side)
            at = [self.cite(where, side, lo, hi, name) for lo, hi, _ in found[side][name]]
            out.append({"file": file, "name": name, "change": change, "at": at, "dump": dumps[side]})
        return out

    @staticmethod
    def _own(found: dict, changed: set[int]) -> set[str]:
        """The functions with a changed line that is not a function's inside them."""
        owner = _innermost([(lo, hi, name) for name, spans in found.items() for lo, hi, _ in spans])
        return {owner[n] for n in changed if n in owner}

    def _loose(self, file: str, texts: list, found: list, spans: list) -> list[tuple[str, int, int, str]]:
        """(file, side, line, text) of changed lines outside every function that say something new or lost,
        cited by no entry. An edited line is listed once, as it now reads."""
        rows = [t.split("\n") for t in texts]
        said = [_statements(t) for t in texts]
        out: list[list[int]] = []
        for side in (0, 1):
            inside = {n for held in found[side].values() for lo, hi, _ in held for n in range(lo, hi + 1)}
            here, there = said[side], said[1 - side]
            # A file that cannot be read as Python is read by its lines.
            new = None if here is None or there is None else _lost(here, there)
            out.append(
                [
                    n
                    for n in sorted(spans[side] - inside)
                    if n <= len(rows[side])
                    and (_code(rows[side][n - 1]) if new is None else n in new)
                    and not self.covered(self.changes.path(file, side), side, n, n)
                ]
            )
        listed = [set(out[0]), set(out[1])]
        for old, new in _hunks(spans, [len(r) for r in rows]):
            # A small place that now says something is an edit. In a large one, both sides are listed.
            if len(old) * len(new) <= _EDIT and listed[1].intersection(new):
                listed[0].difference_update(old)
        out[0] = [n for n in out[0] if n in listed[0]]
        return [(file, side, n, rows[side][n - 1].strip()) for side in (0, 1) for n in out[side]]

    def _loose_items(self, lines: list[tuple[str, int, int, str]]) -> list[dict]:
        """The loose lines by file and side; a line taken from one place and put in another is not listed."""
        said = [Counter(text for _, side, _, text in lines if side == s) for s in (0, 1)]
        moved = [said[0] & said[1], said[0] & said[1]]
        kept: dict[tuple[str, int], list[int]] = {}
        for file, side, n, text in lines:
            if moved[side][text]:
                moved[side][text] -= 1
                continue
            kept.setdefault((file, side), []).append(n)
        where = {(f, s): self.changes.path(f, s) for f, s in kept}
        rows = {k: (read_source(self.repo, self.commits[k[1]], where[k]) or "").split("\n") for k in kept}
        return [
            {
                "file": file,
                "name": "",
                "change": "added" if side else "removed",
                "at": [
                    self.cite(where[file, side], side, lo, hi) for lo, hi in _runs(numbers, rows[file, side])
                ],
            }
            for (file, side), numbers in sorted(kept.items())
        ]

    def regions(self) -> list[dict]:
        """Regions of other files that no entry cites."""
        texts: dict[tuple[str, int], list[str]] = {}

        def block(region: dict, side: int) -> str:
            key = region["file"], side
            if key not in texts:
                name = self.changes.path(region["file"], side)
                texts[key] = (read_source(self.repo, self.commits[side], name) or "").split("\n")
            rows = [texts[key][n - 1] for lo, hi in region[("old", "new")[side]] for n in range(lo, hi + 1)]
            return textwrap.dedent("\n".join(rows)).strip("\n")

        out = []
        for region in self.changes.regions:
            file = region["file"]
            if any(
                overlaps(region, c, ("old", "new")[side])
                for side in (0, 1)
                for c in self.cited.get((self.changes.path(file, side), side), [])
            ):
                continue
            blocks = [block(region, side) for side in (0, 1)]
            if blocks[0] == blocks[1]:
                continue
            side = 1 if region["new"] else 0
            name = region["name"]
            out.append(
                {
                    "file": file,
                    "name": "" if name.startswith(("line ", "lines ")) else name,
                    "change": region["change"],
                    "at": [
                        self.cite(self.changes.path(file, side), side, lo, hi)
                        for lo, hi in region[("old", "new")[side]]
                    ],
                    "dump": [blocks[side]],
                }
            )
        return _unmoved(out)


def _unmoved(items: list[dict]) -> list[dict]:
    """The items without each pair of one removed and one added that hold the same code: it only moved."""
    gone: dict[tuple, list[int]] = {}
    for n, item in enumerate(items):
        if item["change"] == "removed":
            gone.setdefault(tuple(item["dump"]), []).append(n)
    dropped: set[int] = set()
    for n, item in enumerate(items):
        if item["change"] == "added" and (spare := gone.get(tuple(item["dump"]))):
            dropped |= {n, spare.pop()}
    return [
        {k: v for k, v in item.items() if k != "dump"} for n, item in enumerate(items) if n not in dropped
    ]


def unnamed(report: dict, repo: str, base: str, head: str, changes: Changes) -> list[dict]:
    """{file, name, change, at: citations} of everything changed that the report does not name."""
    found = _Found(report, repo, (base, head), changes)
    return found.python() + found.regions()
