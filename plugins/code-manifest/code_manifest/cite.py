"""Mechanical citation check: the cited file and lines exist and contain the quoted condition."""

from __future__ import annotations

import re

from .ids import flat, read_source, resolve
from .impact import parse_functions
from .text import say


def _citations(rule: dict, path: str) -> list[tuple[str, dict, str | None, bool]]:
    """Every citation of a rule and of its before body: (where, citation, quoted condition or None, is_before)."""
    out = []
    for prefix, body, before in ((path, rule, False), (path + ".before", rule.get("before") or {}, True)):
        for kind in ("decisions", "outcomes"):
            for i, item in enumerate(body.get(kind) or []):
                if item.get("citation"):
                    where = prefix + "." + kind + "[" + str(i) + "]"
                    out.append((where, item["citation"], item.get("condition"), before))
    return out


def _unquote(condition: str) -> str:
    """A quoted condition without its if/elif/while keyword, trailing colon and not (...) wrapper."""
    text = re.sub(r"^(elif|if|while)\s+", "", flat(condition)).removesuffix(":")
    return text[5:-1] if text.startswith("not (") and text.endswith(")") else text


def _in_function(text: str, file: str, name: str, lo: int, hi: int) -> bool:
    """True when lines lo to hi lie inside the function name (qualified, as the floor names it) in text."""
    return any(f["name"] == name and f["line"] <= lo and hi <= f["end"] for f in parse_functions(text, file))


def check_report(report: dict, repo: str, base: str, head: str) -> list[str]:
    """Problems found in the report's citations; empty means they hold.

    Every citation names a commit: what the code did before cites the base commit and what it does now
    cites the head commit, and the lines are read at that commit.
    """
    problems = []
    for n, rule in enumerate(report.get("rules") or []):
        for where, c, quote, before in _citations(rule, "rules[" + str(n) + "]"):
            want = base if before else head
            if resolve(repo, c.get("commit")) != want:
                which = "base" if before else "head"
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
            elif c.get("function") and not _in_function(text, c["file"], c["function"], lo, hi):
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
            elif quote is not None:
                cited = "".join(lines[lo - 1 : hi]).replace(" ", "").replace("\t", "")
                if _unquote(quote).replace(" ", "") not in cited:
                    problems.append(
                        say("problem_cite_text", path=where, lo=lo, hi=hi, file=c["file"], text=repr(quote))
                    )
    return problems
