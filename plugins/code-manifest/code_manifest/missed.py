"""What the program saw changed and no entry of the report names."""

from __future__ import annotations

import ast
import textwrap
from collections import Counter
from difflib import SequenceMatcher

from .changes import Changes, overlaps
from .ids import norm_file, read_source
from .impact import named_functions, rule_citations

_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _functions(text: str) -> dict[str, list[tuple[int, int, str]]]:
    """By qualified name, (first line, last line, what it does) of each function; empty when unreadable."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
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


def _statements(text: str) -> list[tuple[int, int, str]] | None:
    """(first line, last line, what it says) of each statement outside every function; None when unreadable.

    A class says its name, bases and decorators: its body's statements stand for themselves. Each imported
    name stands for itself, so that imports merged or wrapped say nothing new. A docstring says nothing.
    """
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    found, pending = [], [tree]
    while pending:
        node = pending.pop()
        for child in ast.iter_child_nodes(node):
            if isinstance(child, _DEFS):
                continue
            if isinstance(child, ast.ClassDef):
                head = [*child.decorator_list, *child.bases, *child.keywords]
                said = "class " + child.name + "".join(map(ast.dump, head))
                start = min([child.lineno, *(d.lineno for d in child.decorator_list)])
                found.append((start, child.body[0].lineno - 1, said))
            elif isinstance(child, (ast.Import, ast.ImportFrom)):
                source = f"from {child.level} {child.module} " if isinstance(child, ast.ImportFrom) else ""
                found += [
                    (a.lineno, a.end_lineno, f"{source}import {a.name} {a.asname}") for a in child.names
                ]
            elif isinstance(child, ast.Expr) and isinstance(getattr(child.value, "value", None), str):
                continue
            elif isinstance(child, ast.stmt):
                found.append((child.lineno, child.end_lineno, ast.dump(child)))
            pending.append(child)
    return found


def _lost(held: list, other: list) -> set[int]:
    """The lines whose innermost statements say something the other version says less often."""
    there = Counter(said for *_, said in other)
    here = Counter(said for *_, said in held)
    more = {said for said, n in here.items() if n > there[said]}
    # By line, the narrowest span that covers it and whether any statement of that span says more.
    out: dict[int, tuple[int, bool]] = {}
    for lo, hi, said in held:
        width, new = hi - lo, said in more
        for n in range(lo, hi + 1):
            at = out.get(n)
            if at is None or width < at[0]:
                out[n] = width, new
            elif width == at[0] and new:
                out[n] = width, True
    return {n for n, (_, new) in out.items() if new}


def _code(row: str) -> bool:
    return bool(row.strip()) and not row.lstrip().startswith("#")


def _changed(spans: list) -> set[int]:
    return {n for lo, hi in spans for n in range(lo, hi + 1)}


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
        self.new_names = {old: new for new, old in changes.renamed.items()}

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
            texts = [read_source(self.repo, c, file) or "" for c in self.commits]
            found = [_functions(t) for t in texts]
            spans = [_changed(sides[s]) for s in ("old", "new")]
            functions += self._unnamed_functions(file, found, spans)
            lines += self._loose(file, texts, found, spans)
        return _unmoved(functions) + self._loose_items(lines)

    def _unnamed_functions(self, file: str, found: list, spans: list) -> list[dict]:
        out = []
        for name in sorted({*found[0], *found[1]}):
            there = [name in found[0], name in found[1]]
            own = [self._own(found[s], name, spans[s]) for s in (0, 1)]
            if not (own[0] or own[1]) or (file, name) in self.named:
                continue
            if not there[1] and (self.new_names.get(file), name) in self.named:
                continue
            dumps = [sorted(d for _, _, d in found[s].get(name, [])) for s in (0, 1)]
            if dumps[0] == dumps[1]:
                continue
            side = 1 if there[1] else 0
            change = "changed" if all(there) else "added" if there[1] else "removed"
            at = [self.cite(file, side, lo, hi, name) for lo, hi, _ in found[side][name]]
            out.append({"file": file, "name": name, "change": change, "at": at, "dump": dumps[side]})
        return out

    @staticmethod
    def _own(found: dict, name: str, changed: set[int]) -> set[int]:
        """The changed lines of a function that are not a function's inside it."""
        mine = {n for lo, hi, _ in found.get(name, []) for n in range(lo, hi + 1) if n in changed}
        for other, spans in found.items() if mine else ():
            if other.startswith(name + "."):
                mine -= {n for lo, hi, _ in spans for n in range(lo, hi + 1)}
        return mine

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
                    and not self.covered(file, side, n, n)
                ]
            )
        for tag, lo, hi, first, last in SequenceMatcher(None, *rows, autojunk=False).get_opcodes():
            if tag == "replace" and any(first < n <= last for n in out[1]):
                out[0] = [n for n in out[0] if not lo < n <= hi]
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
        rows = {(f, s): (read_source(self.repo, self.commits[s], f) or "").split("\n") for f, s in kept}
        return [
            {
                "file": file,
                "name": "",
                "change": "added" if side else "removed",
                "at": [self.cite(file, side, lo, hi) for lo, hi in _runs(numbers, rows[file, side])],
            }
            for (file, side), numbers in sorted(kept.items())
        ]

    def regions(self) -> list[dict]:
        """Regions of other files that no entry cites."""
        texts: dict[tuple[str, int], list[str]] = {}

        def block(region: dict, side: int) -> str:
            key = region["file"], side
            if key not in texts:
                texts[key] = (read_source(self.repo, self.commits[side], region["file"]) or "").split("\n")
            rows = [texts[key][n - 1] for lo, hi in region[("old", "new")[side]] for n in range(lo, hi + 1)]
            return textwrap.dedent("\n".join(rows)).strip("\n")

        out = []
        for region in self.changes.regions:
            file = region["file"]
            if any(
                overlaps(region, c, ("old", "new")[side])
                for side in (0, 1)
                for c in self.cited.get((file, side), [])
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
                    "at": [self.cite(file, side, lo, hi) for lo, hi in region[("old", "new")[side]]],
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
