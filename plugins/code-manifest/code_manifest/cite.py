"""Mechanical citation check: the cited file and lines exist and contain the quoted condition."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

from .changes import Changes, inspect_range, overlaps
from .defs import definitions
from .flow import marks
from .ids import flat, norm_file, read_source, resolve
from .impact import entry_parts, parse_functions, rule_citations
from .impact_names import exclusive
from .pairing import code_lines, places
from .text import say

_SYNTAX = json.loads((Path(__file__).parent / "data" / "condition_syntax.json").read_text(encoding="utf-8"))
_CONTEXT_LINES = _SYNTAX["context_lines"]
_FLOW = json.loads((Path(__file__).parent / "data" / "flow.json").read_text(encoding="utf-8"))
_QUOTED = re.compile(r""""((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|`([^`]*)`""")
_NUMBER = re.compile(r"(?<![\w.])\d(?:[\d_]*\d)(?![\w.])")
_ASSIGNED_TEXT = re.compile(r"""^\s*[A-Za-z_]\w*\s*=(?!=)\s*(["'])((?:(?!\1)[^\\])*)\1""", re.MULTILINE)
# A plain assignment at the start of a line; ":=" and "==" are not one.
_ASSIGNED = re.compile(r"^\s*([A-Za-z_]\w*)\s*[-+*/|]?=(?!=)", re.MULTILINE)
# Code pasted into a when: a backticked "if ...", or a bare one that holds code's punctuation.
_PASTED = re.compile(r"`\s*if\b[^`]*`|^\s*if\b.*(?:\w\(|==|!=|<=|>=|&&|\|\||\w_\w|:\s*$)")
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
                        for name in {region["file"], region.get("renamed_from", region["file"])}:
                            regions_by_file[name].append(region)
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


def _holder(functions: list, line: int) -> object:
    """The innermost function that holds a line, or None."""
    return max((f for f in functions if f.line <= line <= f.end), key=lambda f: f.line, default=None)


def _part_only(step: dict, lo: int, first: int, lines: list[str]) -> bool:
    """True when the step starts its work before the condition does: the condition is on a part of it."""
    if step["to"] in _FLOW["outside_lanes"]:
        return first - lo > _FLOW["part_lines"]
    return first > lo and _named(step["to"], "\n".join(lines[lo - 1 : first - 1]))


def _tied_conditions(
    step: dict, span: tuple[int, int], lines: list[str], decisions: list[tuple[dict, str]], file: str
) -> list[tuple[dict, str]]:
    """The conditions a step depends on, as (citation, quoted condition).

    A condition counts when its cited lines overlap the step's lines or end on the line just above them,
    or when they assign a name the step's lines use. A condition that itself calls the step's target does not.
    """
    lo, hi = span
    used = "\n".join(lines[lo - 1 : hi])
    functions = [d for d in definitions("\n".join(lines), file) if d.kind == "function"]
    found = []
    for c, condition in decisions:
        first, last = int(c["start_line"]), int(c.get("end_line", c["start_line"]))
        if step["to"] not in _FLOW["outside_lanes"] and _named(step["to"], condition):
            continue
        # A condition inside another function, the called one too, is not the step's.
        where = _holder(functions, first)
        if where and where != _holder(functions, lo) and not lo <= where.line <= hi:
            continue
        if file.endswith(".py") and exclusive("\n".join(lines), first, lo):
            continue
        if lo < first <= hi and _part_only(step, lo, first, lines):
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


def _called_again(steps: list[dict], first: int, last: int, name: str) -> bool:
    """True when name may have run anew between two places, so its steps may start from the top again.

    That is when a step between goes into name, or is taken by a function that calls it on this side.
    """
    if name in _FLOW["outside_lanes"]:
        return False
    callers = {step["from"] for step in steps if step["to"] == name}
    return any(step["to"] == name or step["from"] in callers for step in steps[first + 1 : last])


def _twice_problems(side: str, steps: list[dict]) -> list[str]:
    """The same step listed twice on one side with no new call into its function between."""
    problems, seen = [], {}
    for n, step in enumerate(steps):
        c = step["citation"]
        key = (step["from"], step["to"], step["text"], step.get("when") or "")
        key += (norm_file(c["file"]), c["start_line"], c.get("end_line", c["start_line"]))
        if key in seen and not _called_again(steps, seen[key], n, step["from"]):
            where = "flow." + side + "[" + str(n) + "]"
            problems.append(say("problem_flow_twice", path=where, other="[" + str(seen[key]) + "]"))
        seen[key] = n
    return problems


def _changed_lines(changes: Changes) -> dict[str, dict[str, list[tuple[int, int]]]]:
    """By file, the line ranges of the diff's hunks on the old and new sides."""
    found: dict = defaultdict(lambda: {"old": [], "new": []})
    hunks = [*changes.python.items(), *((r["file"], r) for r in changes.regions)]
    for file, sides in hunks:
        for at, side in enumerate(("old", "new")):
            found[norm_file(changes.path(file, at))][side] += sides[side]
    return found


def _has_function(text: str, file: str, name: str) -> bool:
    """True when the file's text defines (Python) or names (other languages) the function."""
    if file.endswith(".py"):
        return any(f["name"] == name for f in parse_functions(text, file))
    return _named(name, text)


def _step_code(step: dict, repo: str, loose: bool = True) -> tuple[str, ...]:
    """The code a step cites, as tokens: the lines that call its target, or all of them.

    Loose drops what closes a line, to compare lines; a call is read with its brackets.
    """
    c = step["citation"]
    lines = (read_source(repo, c.get("commit"), c["file"]) or "").splitlines()
    span = _lines_of(c, lines)
    if not span:
        return ()
    cited = lines[span[0] - 1 : span[1]]
    if step["to"] not in _FLOW["outside_lanes"]:
        cited = [line for line in cited if _named(step["to"], line)] or cited
    return tuple(t for line in code_lines("\n".join(cited), loose=loose) for t in line)


def step_codes(flow: dict, repo: str, loose: bool = True) -> tuple[list, list]:
    """Both sides' step codes."""
    return tuple([_step_code(step, repo, loose) for step in flow[side]] for side in ("before", "after"))


def _still_held(step: dict, code: tuple[str, ...], repo: str, head: str, new_names: dict) -> bool:
    """True when the new file's function of the step's caller, or else the file, holds the step's code."""
    file = norm_file(step["citation"]["file"])
    file = new_names.get(file, file)
    text = read_source(repo, head, file)
    if text is None or not code:
        return False
    lines = code_lines(text, loose=True)
    if held := [d for d in definitions(text, file) if d.name == step["from"]]:
        lines = [line if any(d.line <= n <= d.end for d in held) else [] for n, line in enumerate(lines, 1)]
    return bool(places(lines, list(code)))


def flow_marks(
    flow: dict, repo: str, head: str, renamed: dict[str, str] | None = None
) -> tuple[list[str], list[str]]:
    """The marks of both sides, the cited code read. renamed gives a renamed file's old name by its new."""
    new_names = {old: new for new, old in (renamed or {}).items()}
    cited = step_codes(flow, repo)
    stays = frozenset(
        i for i, step in enumerate(flow["before"]) if _still_held(step, cited[0][i], repo, head, new_names)
    )
    return marks(flow["before"], flow["after"], cited, stays, step_codes(flow, repo, loose=False))


def unchanged_steps(flow: dict, repo: str, base: str, head: str, changes: Changes) -> dict[str, list[int]]:
    """Per side, the numbers (from 1) of New or Gone steps whose cited lines hold no line of the diff.

    Any line of a hunk counts as changed, a comment or an indent too: the diff is what the floor reads,
    and telling those apart needs each language's rules. Every line counts as changed in a file the diff
    does not show (skipped), and in a function or file that the other commit does not have.
    """
    lines = _changed_lines(changes)
    skipped = {norm_file(item["file"]) for item in changes.skipped}
    old, new = flow_marks(flow, repo, head, changes.renamed)
    new_names = {was: now for now, was in changes.renamed.items()}
    old_names = changes.renamed
    found: dict[str, list[int]] = {}
    for side, side_marks, hunk_side, want, other in (
        ("before", old, "old", base, head),
        ("after", new, "new", head, base),
    ):
        for n, (step, mark) in enumerate(zip(flow[side], side_marks, strict=True), 1):
            c = step["citation"]
            file = norm_file(c["file"])
            if mark not in ("New", "Gone") or file in skipped or resolve(repo, c.get("commit")) != want:
                continue
            lo, hi = int(c["start_line"]), int(c.get("end_line", c["start_line"]))
            if any(start <= hi and end >= lo for start, end in lines.get(file, {}).get(hunk_side, ())):
                continue
            names = new_names if side == "before" else old_names
            text = read_source(repo, other, names.get(file, file))
            caller = step["from"]
            if text is None or (
                caller not in _FLOW["outside_lanes"] and not _has_function(text, file, caller)
            ):
                continue
            found.setdefault(side, []).append(n)
    return found


def unchanged_warnings(flow: dict, unchanged: dict[str, list[int]]) -> list[str]:
    """A warning for each unchanged step that the diagram does not itself show to be newly run.

    A step is left alone when its function enters the picture on its side only: the step that calls it
    is the news, and what it then runs is in no list of the other side.
    """
    found = []
    for side, other, mark, word, ran in (
        ("before", "after", "Gone", "No longer runs", "still run"),
        ("after", "before", "New", "Now runs", "ran before"),
    ):
        there = {name for step in flow[other] for name in (step["from"], step["to"])}
        entered = {step["to"] for step in flow[side]} - there - set(_FLOW["outside_lanes"])
        for n in unchanged.get(side, []):
            step = flow[side][n - 1]
            if step["from"] in entered:
                continue
            c = step["citation"]
            found.append(
                say(
                    "warn_flow_unchanged",
                    path="flow." + side + "[" + str(n - 1) + "]",
                    source=step["from"],
                    to=step["to"],
                    mark=mark,
                    file=c["file"],
                    lo=c["start_line"],
                    hi=c.get("end_line", c["start_line"]),
                    ran=ran,
                    other=other,
                    word=word,
                )
            )
    return found


def flow_hints(flow: dict) -> list[str]:
    """Hints that never cost a try: steps of one function in backwards line order, code pasted into when."""
    found = []
    for side in ("before", "after"):
        steps = flow[side]
        last: dict[str, int] = {}
        for n, step in enumerate(steps):
            if _PASTED.search(step.get("when") or ""):
                where = "flow." + side + "[" + str(n) + "]"
                found.append(say("warn_flow_code", path=where, text=repr(step["when"])))
            name = step["from"]
            if name in _FLOW["outside_lanes"]:
                continue
            if name in last and not _called_again(steps, last[name], n, name):
                was, now = steps[last[name]]["citation"], step["citation"]
                end = int(now.get("end_line", now["start_line"]))
                if norm_file(was["file"]) == norm_file(now["file"]) and end < int(was["start_line"]):
                    found.append(
                        say(
                            "warn_flow_order",
                            side=side,
                            first=last[name],
                            second=n,
                            name=name,
                            line=now["start_line"],
                            before=was["start_line"],
                        )
                    )
            last[name] = n
    return found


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
        problems += _step_problems(side, steps) + _twice_problems(side, steps)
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
                for cited, condition in _tied_conditions(step, span, lines, decisions.get(file, []), file):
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
    parts = entry_parts(rule)
    entry = parts[0] if parts else ""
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


def _on_the_way(cited: dict, steps: list[dict], repo: str) -> bool:
    """False for a condition in a branch no step of its function passes."""
    file = norm_file(cited["file"])
    if not file.endswith(".py"):
        return True
    text = read_source(repo, cited["commit"], file) or ""
    line = int(cited["start_line"])
    held = [f for f in parse_functions(text, file) if f["line"] <= line <= f["end"]]
    if not held:
        return True
    lo, hi = max((f["line"], f["end"]) for f in held)
    here = [int(c["citation"]["start_line"]) for c in steps if norm_file(c["citation"]["file"]) == file]
    here = [at for at in here if lo <= at <= hi]
    return not here or any(not exclusive(text, line, at) for at in here)


def flow_notes(
    flow: dict, rules: list[dict], repo: str, base: str, head: str, changes: Changes | None = None
) -> dict:
    """What the page adds to a checked flow, per side.

    Conditions not in its words, so a condition the checks cannot require still reaches the reader; the
    marks the cited code gives; and, given the diff, the New or Gone steps whose lines did not change.
    """
    notes = {}
    unchanged = unchanged_steps(flow, repo, base, head, changes) if changes else {}
    settled = dict(
        zip(("before", "after"), flow_marks(flow, repo, head, changes and changes.renamed), strict=True)
    )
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
                file = norm_file(c["file"])
                for cited, condition in _tied_conditions(step, span, lines, decisions.get(file, []), file):
                    first = int(cited["start_line"])
                    tied.add((cited["file"], first, int(cited.get("end_line", first)), condition))
        decisions = {
            file: [d for d in found if _on_the_way(d[0], steps, repo)] for file, found in decisions.items()
        }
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
        plain = marks(flow["before"], flow["after"])[side == "after"]
        if missing or side in unchanged or settled[side] != plain:
            notes[side] = {"missing": list(missing.values())}
            if side in unchanged:
                notes[side]["unchanged"] = unchanged[side]
            if settled[side] != plain:
                notes[side]["marks"] = settled[side]
    return notes
