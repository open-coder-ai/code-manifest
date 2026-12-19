"""Mechanical citation check: the cited file and lines exist and contain the quoted condition."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

from .changes import inspect_range, overlaps
from .ids import flat, norm_file, read_source, resolve
from .impact import parse_functions, rule_citations
from .text import say

_SYNTAX = json.loads((Path(__file__).parent / "data" / "condition_syntax.json").read_text(encoding="utf-8"))
_CONTEXT_LINES = _SYNTAX["context_lines"]


def _unquote(condition: str, python: bool = False) -> str:
    """Strip condition syntax surrounding the expression, using Python's original rules for .py."""
    syntax = _SYNTAX["python" if python else "text"]
    text = re.sub(syntax["leading"], "", flat(condition))
    text = re.sub(syntax["trailing"], "", text)
    if not python:
        text = text.strip()
    for start, end in syntax["wrappers"]:
        if text.startswith(start) and text.endswith(end):
            return text[len(start) : -len(end)]
    return text


def _in_function(text: str, file: str, name: str, lo: int, hi: int) -> bool:
    """True when lines lo to hi lie inside the function name (qualified, as the floor names it) in text."""
    return any(f["name"] == name and f["line"] <= lo and hi <= f["end"] for f in parse_functions(text, file))


def check_report(
    report: dict, repo: str, base: str, head: str, regions: list[dict] | None = None
) -> list[str]:
    """Problems found in the report's citations; empty means they hold.

    Every citation names a commit: what the code did before cites the base commit and what it does now
    cites the head commit, and the lines are read at that commit.
    """
    problems = []
    regions_by_file: dict[str, list[dict]] | None = None
    for n, rule in enumerate(report.get("rules") or []):
        for where, c, quote, before in rule_citations(rule, "rules[" + str(n) + "]"):
            want = base if before else head
            which = "base" if before else "head"
            if resolve(repo, c.get("commit")) != want:
                commit = c.get("commit") or "none"
                problems.append(
                    say("problem_cite_commit", path=where, commit=commit, which=which, want=want[:12])
                )
                continue
            text = read_source(repo, c["commit"], c["file"])
            if text is None:
                problems.append(say("problem_cite_read", path=where, file=c["file"], where=c["commit"]))
                continue
            lines = text.splitlines()
            lo, hi = c["start_line"], c.get("end_line", c["start_line"])
            if not 1 <= lo <= hi <= len(lines):
                problems.append(say("problem_cite_range", path=where, lo=lo, hi=hi, file=c["file"]))
                continue
            file = norm_file(c["file"])
            python = file.endswith(".py")
            if python and c.get("function") and not _in_function(text, file, c["function"], lo, hi):
                problems.append(
                    say(
                        "problem_cite_function",
                        path=where,
                        lo=lo,
                        hi=hi,
                        function=c["function"],
                        file=c["file"],
                    )
                )
                continue
            if not python:
                if regions_by_file is None:
                    regions_by_file = defaultdict(list)
                    if regions is None:
                        regions = inspect_range(repo, base, head).regions
                    for region in regions:
                        regions_by_file[region["file"]].append(region)
                side = "old" if before else "new"
                if not any(
                    overlaps(region, c, side, _CONTEXT_LINES) for region in regions_by_file.get(file, ())
                ):
                    problems.append(
                        say("problem_cite_region", path=where, lo=lo, hi=hi, file=c["file"], side=which)
                    )
                    continue
            if quote is not None:
                cited = "".join(lines[lo - 1 : hi]).replace(" ", "").replace("\t", "")
                if _unquote(quote, python).replace(" ", "") not in cited:
                    problems.append(
                        say("problem_cite_text", path=where, lo=lo, hi=hi, file=c["file"], text=repr(quote))
                    )
    return problems
