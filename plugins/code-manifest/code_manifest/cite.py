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
_FLOW = json.loads((Path(__file__).parent / "data" / "flow.json").read_text(encoding="utf-8"))
_QUOTED = re.compile(r""""((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|`([^`]*)`""")
_NUMBER = re.compile(r"(?<![\w.])\d(?:[\d_]*\d)(?![\w.])")
_ASSIGNED_TEXT = re.compile(r"""^\s*[A-Za-z_]\w*\s*=(?!=)\s*(["'])((?:(?!\1)[^\\])*)\1""", re.MULTILINE)
# A plain assignment at the start of a line; ":=" and "==" are not one.
_ASSIGNED = re.compile(r"^\s*([A-Za-z_]\w*)\s*[-+*/|]?=(?!=)", re.MULTILINE)
_LOCATION_EXTENSIONS = frozenset(
    json.loads((Path(__file__).parent / "data" / "location_extensions.json").read_text(encoding="utf-8"))[
        "extensions"
    ]
)
# A file token with an extension, then :N or line/lines N. A file name with no line number is allowed.
_PLAIN_LOCATION = re.compile(
    r"(?P<token>[^\s]*\.(?P<ext>[A-Za-z][A-Za-z0-9]*))(?::\d+|\s+lines?\s+\d+)",
    re.IGNORECASE,
)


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


def _plain_strings(value: object):
    """Yield prose strings in rich text, skipping cite objects."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _plain_strings(item)
    elif isinstance(value, dict) and "cite" not in value:
        for item in value.values():
            yield from _plain_strings(item)


def _section_label(index: int, section: dict) -> str:
    """Name a section for an error: its index and heading when it has one."""
    heading = section.get("heading")
    label = "sections[" + str(index) + "]"
    return label + ' "' + heading + '"' if heading else label


def _has_plain_location(text: str) -> bool:
    """True when text holds a source or text file location that is not part of a URL."""
    for match in _PLAIN_LOCATION.finditer(text):
        token = match.group("token")
        if "://" in token:
            continue
        if match.group("ext").lower() in _LOCATION_EXTENSIONS:
            return True
    return False


def plain_location_problems(report: dict) -> list[str]:
    """Refuse file-and-line locations written as plain text in table cells or text sections."""
    problems = []
    for index, section in enumerate(report.get("sections") or []):
        if not isinstance(section, dict):
            continue
        kind = section.get("type")
        texts: list[object] = []
        if kind == "text":
            texts.append(section.get("text"))
        elif kind == "table":
            for row in section.get("rows") or []:
                if isinstance(row, list):
                    texts.extend(row)
        else:
            continue
        label = _section_label(index, section)
        for value in texts:
            for text in _plain_strings(value):
                if _has_plain_location(text):
                    problems.append(say("problem_plain_location", section=label, text=repr(text)))
    return problems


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


def _named(name: str, text: str) -> bool:
    """True when the last part of a lane name stands in text as a whole word (Class for Class.__init__)."""
    parts = re.split(r"\.|::", name.removesuffix("()"))
    last = parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1]
    return bool(last) and re.search(r"(?<![\w$])" + re.escape(last) + r"(?![\w$])", text) is not None


def _lines_of(c: dict, lines: list[str]) -> tuple[int, int] | None:
    """The cited (first, last) line numbers, or None when they are outside the file."""
    lo, hi = int(c["start_line"]), int(c.get("end_line", c["start_line"]))
    return (lo, hi) if 1 <= lo <= hi <= len(lines) else None


def _tied_conditions(
    step: dict, span: tuple[int, int], lines: list[str], decisions: list[tuple[dict, str]]
) -> list[tuple[dict, str]]:
    """The conditions a step depends on, as (citation, quoted condition).

    A condition counts when its cited lines overlap the step's lines or end on the line just above them,
    or when they assign a name the step's lines use. A condition that itself calls the step's target does not.
    """
    lo, hi = span
    used = "\n".join(lines[lo - 1 : hi])
    found = []
    for c, condition in decisions:
        first, last = int(c["start_line"]), int(c.get("end_line", c["start_line"]))
        if step["to"] not in _FLOW["outside_lanes"] and _named(step["to"], condition):
            continue
        near = (first <= hi and last >= lo) or last == lo - 1
        if not near:
            body = "\n".join(lines[first - 1 : last])
            names = set(_ASSIGNED.findall(body)) - set(_FLOW["ignored_names"])
            near = first < lo and any(_named(name, used) for name in names)
        if near:
            found.append((c, condition))
    return found


def _step_problems(side: str, steps: list[dict]) -> list[str]:
    """Too many steps on one side."""
    problems = []
    if len(steps) > _FLOW["max_steps"]:
        problems.append(say("problem_flow_steps", side=side, count=len(steps), limit=_FLOW["max_steps"]))
    return problems


def _lane_problems(flow: dict) -> list[str]:
    """Too many lanes over both sides together, which share one set of positions."""
    steps = (*flow["before"], *flow["after"])
    names = list(dict.fromkeys(name for step in steps for name in (step["from"], step["to"])))
    if len(names) <= _FLOW["max_lanes"]:
        return []
    listed = ", ".join(names)
    return [say("problem_flow_lanes", count=len(names), names=listed, limit=_FLOW["max_lanes"])]


def _decisions_by_file(bodies: list[dict], repo: str, want: str) -> dict[str, list[tuple[dict, str]]]:
    """(citation, condition) of each decision cited at the commit want, by file."""
    found: dict[str, list[tuple[dict, str]]] = defaultdict(list)
    for body in bodies:
        for d in body.get("decisions") or []:
            c = d.get("citation")
            if c and d.get("condition") and resolve(repo, c.get("commit")) == want:
                found[norm_file(c["file"])].append((c, d["condition"]))
    return found


def _rule_body(rule: dict, side: str) -> dict:
    return (rule.get("before") or {}) if side == "before" else rule


def check_flow(flow: dict, rules: list[dict], repo: str, base: str, head: str) -> list[str]:
    """Problems in a schema-valid flow; empty means its steps hold.

    Before steps are read at the base commit and after steps at the head. Unlike check_report, a step may
    cite lines far from any change. The order of steps is not checked.
    """
    if not flow["before"] and not flow["after"]:
        return [say("problem_flow_empty")]
    problems = _lane_problems(flow)
    outside = _FLOW["outside_lanes"]
    for side, want, which in (("before", base, "base"), ("after", head, "head")):
        steps = flow[side]
        problems += _step_problems(side, steps)
        decisions = _decisions_by_file([_rule_body(rule, side) for rule in rules], repo, want)
        for n, step in enumerate(steps):
            where = "flow." + side + "[" + str(n) + "]"
            c = step["citation"]
            if step["from"] == step["to"]:
                problems.append(say("problem_flow_self", path=where, name=step["from"]))
                continue
            if resolve(repo, c.get("commit")) != want:
                problems.append(
                    say("problem_flow_commit", path=where, commit=c["commit"], which=which, want=want[:12])
                )
                continue
            text = read_source(repo, c["commit"], c["file"])
            if text is None:
                problems.append(say("problem_cite_read", path=where, file=c["file"], where=c["commit"]))
                continue
            lines = text.splitlines()
            span = _lines_of(c, lines)
            if span is None:
                lo, hi = c["start_line"], c.get("end_line", c["start_line"])
                problems.append(say("problem_cite_range", path=where, lo=lo, hi=hi, file=c["file"]))
                continue
            lo, hi = span
            file = norm_file(c["file"])
            if step["to"] not in outside and not _named(step["to"], "\n".join(lines[lo - 1 : hi])):
                problems.append(
                    say(
                        "problem_flow_named",
                        path=where,
                        name=step["to"],
                        file=c["file"],
                        lo=lo,
                        hi=hi,
                        outside=", ".join(outside),
                    )
                )
            caller = step["from"]
            if (
                file.endswith(".py")
                and caller not in outside
                and not _in_function(text, file, caller, lo, hi)
            ):
                problems.append(
                    say("problem_cite_function", path=where, lo=lo, hi=hi, function=caller, file=c["file"])
                )
            if not step.get("when"):
                for cited, condition in _tied_conditions(step, span, lines, decisions.get(file, [])):
                    problems.append(
                        say(
                            "problem_flow_condition",
                            path=where,
                            text=repr(condition),
                            file=cited["file"],
                            lo=cited["start_line"],
                            hi=cited.get("end_line", cited["start_line"]),
                        )
                    )
    return problems


def _describes(rule: dict, name: str) -> bool:
    """True when a rule's entry point or one of its cited functions names the lane."""
    entry = str(rule.get("entry_point") or "").rpartition(" (")[0]
    cited = [c.get("function") or "" for _, c, _, _ in rule_citations(rule)]
    return any(_named(name, text) for text in (entry, *cited))


def _values(condition: str) -> tuple[list[str], list[str]]:
    """The quoted strings (2+ characters) and the numbers (2+ digits) of a condition."""
    strings = [next(filter(None, m.groups()), "") for m in _QUOTED.finditer(condition)]
    numbers = _NUMBER.findall(_QUOTED.sub(" ", condition))
    return [s for s in strings if len(s) >= 2], numbers


def _is_shown(cited: dict, condition: str, lines: list[str], said: str, tied: set) -> bool:
    """True when the words of one side's steps carry a condition.

    Each quoted string and number of the condition, and each string its cited lines assign, must stand in
    said. A condition with no value of its own also needs a step with when that depends on it.
    """
    strings, numbers = _values(condition)
    first, last = int(cited["start_line"]), int(cited.get("end_line", cited["start_line"]))
    assigned = [s for s in _ASSIGNED_TEXT.findall("\n".join(lines[first - 1 : last])) if len(s[1]) >= 2]
    if not all(s in said for s in (*strings, *(value for _, value in assigned))):
        return False
    if not all(re.search(r"(?<!\d)" + n + r"(?!\d)", said) for n in numbers):
        return False
    return bool(strings or numbers) or (cited["file"], first, last, condition) in tied


def flow_notes(flow: dict, rules: list[dict], repo: str, base: str, head: str) -> dict:
    """What a checked flow leaves out, per side: conditions not in its words and names with none listed.

    The page prints both, so a condition the checks cannot require still reaches the reader.
    """
    notes = {}
    for side, want in (("before", base), ("after", head)):
        steps = flow[side]
        names = dict.fromkeys(name for step in steps for name in (step["from"], step["to"]))
        drawn = [name for name in names if name not in _FLOW["outside_lanes"]]
        described = {name: [r for r in rules if _describes(r, name)] for name in drawn}
        used = {id(r): r for found in described.values() for r in found}
        decisions = _decisions_by_file([_rule_body(r, side) for r in used.values()], repo, want)
        targets = {step["to"] for step in steps} & set(drawn)
        tied = set()
        for step in steps:
            c = step["citation"]
            lines = (read_source(repo, c["commit"], c["file"]) or "").splitlines()
            span = _lines_of(c, lines)
            if step.get("when") and span:
                for cited, condition in _tied_conditions(
                    step, span, lines, decisions.get(norm_file(c["file"]), [])
                ):
                    first = int(cited["start_line"])
                    tied.add((cited["file"], first, int(cited.get("end_line", first)), condition))
        said = "\n".join(step.get("when", "") + "\n" + step["text"] for step in steps)
        missing = {}
        for found in decisions.values():
            for cited, condition in found:
                lines = (read_source(repo, cited["commit"], cited["file"]) or "").splitlines()
                # As in check_flow, a condition that itself calls a drawn step's target is in the picture.
                if any(_named(name, condition) for name in targets):
                    continue
                if not _is_shown(cited, condition, lines, said, tied):
                    key = (cited["file"], cited["start_line"], condition)
                    missing[key] = {"condition": condition, "citation": cited}
        unlisted = [
            name
            for name, found in described.items()
            if not _decisions_by_file([_rule_body(r, side) for r in found], repo, want)
        ]
        if missing or unlisted:
            notes[side] = {"missing": list(missing.values()), "unlisted": unlisted}
    return notes
