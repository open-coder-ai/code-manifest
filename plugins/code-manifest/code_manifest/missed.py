"""What the program saw changed and no entry of the report names."""

from __future__ import annotations

import ast
import textwrap
from collections import Counter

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


def _changed(spans: list) -> set[int]:
    return {n for lo, hi in spans for n in range(lo, hi + 1)}


def _runs(lines: list[int]) -> list[tuple[int, int]]:
    """Line numbers as ranges."""
    out: list[tuple[int, int]] = []
    for n in sorted(lines):
        if out and n == out[-1][1] + 1:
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
            lines += [
                (file, side, n, texts[side].split("\n")[n - 1].strip())
                for side in (0, 1)
                for n in self._loose(file, side, texts, found, spans)
            ]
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
        for other, spans in found.items():
            if other.startswith(name + "."):
                mine -= {n for lo, hi, _ in spans for n in range(lo, hi + 1)}
        return mine

    def _loose(self, file: str, side: int, texts: list, found: list, spans: list) -> list[int]:
        """Changed lines of one side that stand in no function, are code and are cited by no entry."""
        rows = texts[side].split("\n")
        inside = {n for held in found[side].values() for lo, hi, _ in held for n in range(lo, hi + 1)}
        return [
            n
            for n in sorted(spans[side] - inside)
            if n <= len(rows)
            and rows[n - 1].strip()
            and not rows[n - 1].lstrip().startswith("#")
            and not self.covered(file, side, n, n)
        ]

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
        return [
            {
                "file": file,
                "name": "",
                "change": "added" if side else "removed",
                "at": [self.cite(file, side, lo, hi) for lo, hi in _runs(numbers)],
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
