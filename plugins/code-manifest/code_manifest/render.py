"""Render a report.json (see report_schema.json) to a code-manifest HTML page."""

from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote, urlparse

from . import flow as flows
from .text import say

TEMPLATE_DIR = Path(__file__).parent / "templates"
_TOKEN = re.compile(r"__([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*)__")
_templates: dict[str, str] = {}
_OUTCOME_OPENERS = set(
    json.loads((Path(__file__).parent / "data" / "outcome_openers.json").read_text(encoding="utf-8"))
)
# The outcome operations the top panel repeats; every other operation stays in its function's entry only.
_REACH_OPERATIONS = set(
    json.loads((Path(__file__).parent / "data" / "reach_operations.json").read_text(encoding="utf-8"))
)
GOLD_SHOWN = 3
SKIPPED_SHOWN = 5


class ReportError(ValueError):
    """The report has a value the renderer cannot place."""


# ---------------------------------------------------------------- templates


def _template(name: str) -> str:
    """Read a template file once and keep it."""
    if name not in _templates:
        template = (TEMPLATE_DIR / name).read_text(encoding="utf-8")
        if name == "explainer_launch.txt":
            instructions = TEMPLATE_DIR.parent / "prompt_templates" / "explainer.md"
            template += "\n" + instructions.read_text(encoding="utf-8")
        if name == "reader_launch.txt":
            instructions = TEMPLATE_DIR.parent / "prompt_templates" / "reader.md"
            template += "\n" + instructions.read_text(encoding="utf-8")
        _templates[name] = template
    return _templates[name]


def plain_words_text() -> str:
    """The glossary list from data/plain_words.json, one pair per line."""
    pairs = json.loads((Path(__file__).parent / "data" / "plain_words.json").read_text(encoding="utf-8"))
    return "\n".join(item["code"] + " -> " + item["plain"] for item in pairs)


def fill(_template_name: str, **values: str) -> str:
    """Fill templates/<name> with values keyed by lower-case token name."""
    template = _template(_template_name)
    if "__PLAIN_WORDS__" in template:
        template = template.replace("__PLAIN_WORDS__", plain_words_text())
    wanted = set(_TOKEN.findall(template))
    given = {k.upper() for k in values}
    if wanted != given:
        raise ReportError(f"template {_template_name}: tokens {sorted(wanted)} but got {sorted(given)}")
    return _TOKEN.sub(lambda m: values[m.group(1).lower()], template)


# ---------------------------------------------------------------- primitives


def esc(value: object) -> str:
    """HTML-escape a value for text or a quoted attribute."""
    return html.escape("" if value is None else str(value), quote=True)


def safe_href(href: object) -> str | None:
    """Return href if it is an http(s) link, a fragment or a relative path."""
    if not isinstance(href, str):
        return None
    href = href.lstrip(" ")
    if not href or "\\" in href or any(ord(c) < 32 or ord(c) == 127 for c in href):
        return None
    if href.startswith("#"):
        return href
    try:
        parsed = urlparse(href)
    except ValueError:
        return None
    if parsed.scheme.lower() in ("http", "https"):
        return href if parsed.netloc else None
    if parsed.scheme or href.startswith("//"):
        return None
    return href


def _kind(value: object, what: str) -> str:
    """Return value if it is a safe class suffix, else raise."""
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z-]*", value):
        raise ReportError(f"{what}: bad kind {value!r}")
    return value


STATUS = {
    "new": ("new", "New"),
    "changed": ("changed", "Changed"),
    "missing": ("missing", "Missing"),
}


def status_tag(status: str, label: str | None = None) -> str:
    """The tag for a rule status."""
    if status not in STATUS:
        raise ReportError(f"unknown status {status!r}")
    kind, default = STATUS[status]
    return fill("tag.html", kind=kind, label=esc(label or default))


def tag(item: dict) -> str:
    """The tag for a {label, kind} item."""
    return fill("tag.html", kind=_kind(item.get("kind"), "tag"), label=esc(item.get("label")))


# ---------------------------------------------------------------- citations


def cite_text(c: dict) -> str:
    """The text of a citation: file:lines · function."""
    start, end = c.get("start_line"), c.get("end_line")
    lines = ""
    if start is not None:
        lines = f":{start}" if end in (None, start) else f":{start}-{end}"
    fn = f" · {c['function']}" if c.get("function") else ""
    return f"{c['file']}{lines}{fn}"


def cite_url(c: dict, repo: dict) -> str | None:
    """The link for a citation, or None when there is no safe one."""
    if c.get("url"):
        return safe_href(c["url"])
    template = repo.get("url_template")
    if not template or not re.fullmatch(r"[0-9a-f]{7,40}", str(c.get("commit") or "")):
        return None
    if c.get("start_line") is None:
        return None
    start, end = c["start_line"], c.get("end_line")
    anchor = f"L{start}" if end in (None, start) else f"L{start}-L{end}"
    url = (
        template.replace("{commit}", quote(str(c["commit"]), safe=""))
        .replace("{file}", quote(str(c["file"]), safe="/"))
        .replace("{lines}", anchor)
    )
    return safe_href(url)


def cite(c: dict, repo: dict) -> str:
    """A citation as a link to its file line at its commit, or as plain text when there is no safe link."""
    text = esc(cite_text(c))
    href = cite_url(c, repo)
    if href:
        return fill("cite.html", href=esc(href), text=text)
    return fill("cite_plain.html", text=text)


# ---------------------------------------------------------------- rich text

_WRAP = {"code": "code", "b": "b", "strong": "strong"}
_SPAN = {"sub": "sub", "at": "at", "tw": "tw", "arr": "arr", "ccode": "ccode"}


def rich(items: object, repo: dict) -> str:
    """Render inline text: a string, or a list of strings and one-key objects."""
    if items is None:
        return ""
    if isinstance(items, str):
        return esc(items)
    out = []
    for item in items:
        if isinstance(item, str):
            out.append(esc(item))
            continue
        if not isinstance(item, dict) or len(item) != 1:
            raise ReportError(f"bad inline item {item!r}")
        ((key, value),) = item.items()
        if key in _WRAP:
            out.append(fill("inline_wrap.html", tag=_WRAP[key], text=esc(value)))
        elif key in _SPAN:
            out.append(fill("inline_span.html", **{"class": _SPAN[key], "text": esc(value)}))
        elif key == "cite":
            out.append(cite(value, repo))
        elif key == "tag":
            out.append(tag(value))
        elif key == "link":
            href = safe_href(value.get("href"))
            text = esc(value.get("text"))
            out.append(fill("link.html", href=esc(href), text=text) if href else text)
        else:
            raise ReportError(f"unknown inline kind {key!r}")
    return "".join(out)


def labelled_p(template: str, item: dict | None) -> str:
    """A paragraph with an optional bold label, such as 'What it does.'"""
    if not item:
        return ""
    label = fill("label_b.html", label=esc(item["label"])) if item.get("label") else ""
    return fill(template, content=label + esc(item.get("text")))


# ---------------------------------------------------------------- rules


def decisions_html(decisions: list | None, repo: dict) -> str:
    """The ordered conditions of a function as a list."""
    if not decisions:
        return ""
    items = []
    for d in decisions:
        effect = fill("effect.html", text=esc(d["effect"])) if d.get("effect") else ""
        at = fill("at_cite.html", cite=cite(d["citation"], repo)) if d.get("citation") else ""
        mode = d.get("mode")
        lead = fill("tag.html", kind="mode", label=esc(mode)) + " " if mode and mode != "none" else ""
        items.append(
            fill(
                "decision.html",
                lead=lead,
                condition=esc(d.get("condition")),
                effect=effect,
                at=at,
            )
        )
    return fill("decisions.html", items="".join(items))


def outcome_target(target: object) -> str:
    """The outcome target, with a common opening word lower-cased and every other capital kept."""
    text = "" if target is None else str(target)
    if not text:
        return text
    word, sep, rest = text.partition(" ")
    if word.lower() in _OUTCOME_OPENERS:
        word = word.lower()
    return word + sep + rest


def outcomes_html(outcomes: list | None, repo: dict, *, before: bool = False) -> str:
    """The outcomes line of a function, labelled so the before list and the current list stay apart."""
    if not outcomes:
        return ""
    parts = []
    for o in outcomes:
        part = esc(" ".join(x for x in (o.get("operation"), outcome_target(o.get("target"))) if x))
        if o.get("citation"):
            part += fill("at_cite.html", cite=cite(o["citation"], repo))
        parts.append(part)
    if before:
        label = "Did before:"
    else:
        # Only a return hands back a value; any other operation changes something, so it is a change.
        label = "Result:" if all(o.get("operation") == "return" for o in outcomes) else "Changes:"
    return fill("changes.html", label=esc(label), content="; ".join(parts))


def before_html(before: dict | None, repo: dict) -> str:
    """What the function did before: its text, conditions and outcomes."""
    if not before:
        return ""
    item = before.get("explanation") or {}
    return fill(
        "before.html",
        text=esc(item.get("text")),
        decisions=decisions_html(before.get("decisions"), repo),
        changes=outcomes_html(before.get("outcomes"), repo, before=True),
    )


def rule_html(rule: dict, repo: dict) -> str:
    """One changed function: now, before, example, conditions, outcomes."""
    decisions = decisions_html(rule.get("decisions"), repo)
    if rule.get("before") and decisions:
        decisions = fill("now.html") + decisions
    return fill(
        "rule.html",
        id=esc(rule["id"]),
        entry=esc(rule["entry_point"]),
        explanation=labelled_p("explanation.html", rule.get("explanation")),
        before=before_html(rule.get("before"), repo),
        example=labelled_p("example.html", rule.get("example")),
        decisions=decisions,
        changes=outcomes_html(rule.get("outcomes"), repo),
    )


# ---------------------------------------------------------------- functions


def slug(name: str) -> str:
    """A lower-case id fragment from a name."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _plural(n: int, word: str) -> str:
    """n word, with an s unless n is 1."""
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def rule_file(rule: dict) -> str:
    """The file a rule belongs to: the path in its entry point, else its area."""
    entry = rule.get("entry_point") or ""
    if entry.endswith(")") and "(" in entry:
        return entry.rsplit("(", 1)[-1][:-1]
    return area_of(rule)


def is_python_rule(rule: dict) -> bool:
    """True when the rule's file is a Python .py file."""
    return rule_file(rule).endswith(".py")


def area_count(rules: list[dict]) -> str:
    """The per-file header count: functions for Python, regions otherwise, both when mixed."""
    functions = sum(1 for rule in rules if is_python_rule(rule))
    regions = len(rules) - functions
    parts = []
    if functions:
        parts.append(_plural(functions, "function"))
    if regions:
        parts.append(_plural(regions, "region"))
    return ", ".join(parts)


FLOW_SHOWN = 3
SPLIT_ABOVE = 150
INDEX_PAGE = "report.html"


def area_of(rule: dict) -> str:
    """The page group of a rule: its area, else the file named in its entry point."""
    return rule.get("area") or rule["entry_point"].rsplit("(", 1)[-1].rstrip(")") or "Changes"


def folded(rule: dict) -> bool:
    """True when the explainer set the rule's behaviour field to unchanged (a changed function only)."""
    return rule["status"] == "changed" and rule.get("behaviour") == "unchanged"


def by_file(rules: list[dict]) -> dict[str, list[dict]]:
    """The rules grouped by file, in order of first appearance."""
    files: dict[str, list[dict]] = {}
    for r in rules:
        files.setdefault(area_of(r), []).append(r)
    return files


def first_sentence(text: object) -> str:
    """The first sentence of a text; the whole text when no clear sentence end is found."""
    joined = " ".join(str(text or "").split())
    for end in re.finditer(r"[.!?](?=\s+[A-Z0-9`(\"'])", joined):
        head = joined[: end.end()]
        # A very short head is a list number or an abbreviation, not a sentence.
        if len(head) >= 15 and not head.endswith(("e.g.", "i.e.", "vs.")) and not re.search(r"\b\d\.$", head):
            return head
    return joined


def code_name(rule: dict) -> str:
    """The function's name in the code: the entry point without its file and without an opening brace."""
    entry = str(rule.get("entry_point") or "")
    name = entry.rpartition(" (")[0] if entry.endswith(")") else ""
    return (name or entry).rstrip().removesuffix("{").rstrip()


def shown_names(rule: dict) -> tuple[str, str, bool]:
    """(headline, code name to put under it, whether the title only repeats the function's own name)."""
    name = code_name(rule)
    title = str(rule.get("title") or "").strip()
    own = title.strip("`").removesuffix("()") in ("", name, name.rsplit(".", 1)[-1])
    return title or name, "" if title in ("", name) else name, own


def code_html(name: str) -> str:
    """The small code name under a headline, or nothing."""
    return fill("codename.html", text=esc(name)) if name else ""


def cap_html(rule: dict, repo: dict) -> str:
    """One function as a fold, closed: its status, plain title and code name.

    The first sentence of its explanation shows too when the title says no more than the function's name.
    """
    title, name, own = shown_names(rule)
    first = first_sentence((rule.get("explanation") or {}).get("text")) if own else ""
    return fill(
        "capability.html",
        tags=status_tag(rule["status"], rule.get("status_label")),
        title=esc(title),
        code=code_html(name),
        first=fill("first.html", text=esc(first)) if first else "",
        body=rule_html(rule, repo).rstrip("\n"),
    )


def is_test_area(name: str) -> bool:
    """True when an area is a test file: a file under a tests or test folder.

    A name alone cannot tell test_runner.py or latest_test.py (source) from test_floor.py (a test),
    so only the folder decides.
    """
    return bool({"tests", "test"} & set(re.split(r"[\\/]", name)[:-1]))


def ordered_areas(rules: list[dict]) -> list[tuple[str, list[dict]]]:
    """The rules grouped by file, source files first and test files last."""
    # sorted is stable, so areas keep their order within source files and within test files.
    return sorted(by_file(rules).items(), key=lambda kv: is_test_area(kv[0]))


def area_ids(names: list[str]) -> dict[str, str]:
    """An anchor id per file, unique after slugging."""
    ids: dict[str, str] = {}
    for name in names:
        base = "area-" + slug(name)
        anchor, n = base, 1
        while anchor in ids.values():
            n += 1
            anchor = f"{base}-{n}"
        ids[name] = anchor
    return ids


def functions_section(report: dict, repo: dict) -> str:
    """The changed functions, grouped by file: source files first, test files last and collapsed."""
    out = []
    areas = ordered_areas(report.get("rules") or [])
    anchors = area_ids([name for name, _ in areas])
    for name, rules in areas:
        shown = [r for r in rules if not folded(r)]
        quiet = [r for r in rules if folded(r)]
        caps = "".join(cap_html(r, repo) for r in shown)
        if quiet:
            caps += fill(
                "fold.html",
                label=esc("Behaviour unchanged"),
                meta=esc(_plural(len(quiet), "function")),
                items="".join(cap_html(r, repo) for r in quiet),
            )
        out.append(
            fill(
                "group.html",
                id=esc(anchors[name]),
                open="" if is_test_area(name) else " open",
                name=esc(name),
                meta=esc(area_count(rules)),
                caps=caps,
            )
        )
    return "".join(out)


def files_html(rules: list[dict]) -> str:
    """The list of files at the top of the card, when the page holds more than one."""
    areas = ordered_areas(rules)
    if len(areas) < 2:
        return ""
    anchors = area_ids([name for name, _ in areas])
    items = "".join(
        fill("file_link.html", id=esc(anchors[name]), name=esc(name), meta=esc(area_count(group)))
        for name, group in areas
    )
    return fill("files.html", items=items)


# ---------------------------------------------------------------- look at this first


def _outcome_key(o: dict) -> tuple[str, str]:
    """What makes two outcomes the same: operation and target, whatever their case and spacing."""
    return tuple(" ".join(str(o.get(k) or "").split()).lower() for k in ("operation", "target"))


def gold_fact(what: str, citation: dict | None, repo: dict) -> str:
    """One line of the panel; its citation shows the file and lines, the function being named above it."""
    at = fill("at_cite.html", cite=cite({**citation, "function": None}, repo)) if citation else ""
    return fill("gold_fact.html", what=what, at=at)


def rule_facts(rule: dict, repo: dict) -> list[str]:
    """The panel lines of one function, from structured fields only."""
    before = rule.get("before") or {}
    if rule["status"] == "missing":
        conditions = before.get("decisions") or []
        had = f" It had {_plural(len(conditions), 'condition')}." if conditions else ""
        cited = [x["citation"] for x in (*conditions, *(before.get("outcomes") or [])) if x.get("citation")]
        return [gold_fact(esc("Function removed." + had), cited[0] if cited else None, repo)]
    old = {_outcome_key(o) for o in before.get("outcomes") or []}
    now = {" ".join(str(d.get("condition") or "").split()) for d in rule.get("decisions") or []}
    facts = []
    for o in rule.get("outcomes") or []:
        key = _outcome_key(o)
        if key[0] in _REACH_OPERATIONS and key not in old:
            text = " ".join(x for x in (o.get("operation"), outcome_target(o.get("target"))) if x)
            facts.append(gold_fact(fill("gold_reach.html", text=esc(text)), o.get("citation"), repo))
    for d in before.get("decisions") or []:
        if " ".join(str(d.get("condition") or "").split()) not in now:
            what = fill("gold_check.html", condition=esc(d.get("condition")))
            facts.append(gold_fact(what, d.get("citation"), repo))
    return facts


def look_first(rules: list[dict], repo: dict, pages: dict[str, str] | None = None) -> list[tuple[bool, str]]:
    """One panel entry per function that has a fact: (whether its file is a test file, the entry).

    pages maps a file to the page that holds it, for the index of a split report.
    """
    entries = []
    for area, group in ordered_areas(rules):
        for rule in group:
            facts = [] if folded(rule) else rule_facts(rule, repo)
            if not facts:
                continue
            title, name, _ = shown_names(rule)
            href = f"{(pages or {}).get(area, '')}#{quote(rule['id'], safe='')}"
            entry = fill(
                "gold_item.html",
                href=esc(href),
                title=esc(title),
                code=code_html(name),
                facts="".join(facts),
            )
            entries.append((is_test_area(area) or is_test_area(rule_file(rule)), entry))
    return entries


def gold_html(entries: list[tuple[bool, str]]) -> str:
    """The panel, or nothing when the report holds no such fact. Test files never take an open place."""
    if not entries:
        return ""
    source = [entry for test, entry in entries if not test]
    shown = source[:GOLD_SHOWN]
    rest = source[GOLD_SHOWN:] + [entry for test, entry in entries if test]
    items = fill("gold_list.html", items="".join(shown)) if shown else ""
    more = ""
    if rest:
        label = f"{len(rest)} more" if shown else f"{len(rest)} more in test files"
        more = fill("gold_more.html", label=esc(label), items=fill("gold_list.html", items="".join(rest)))
    return fill("gold.html", items=items, more=more)


# ---------------------------------------------------------------- flow


def _runs(x: float, y: float, runs: list[tuple[str, bool]]) -> str:
    """One line of picture text."""
    parts = "".join(fill("flow_bold.html", text=esc(t)) if bold else esc(t) for t, bold in runs)
    return fill("flow_text.html", x=str(x), y=str(y), runs=parts)


_MARK_CLASS = {
    "": "",
    "Changes": " fl-changed",
    "Changed": " fl-changed",
    "New": " fl-new",
    "Gone": " fl-gone",
}


def _mark_class(mark: str) -> str:
    """The colour class of a mark."""
    return _MARK_CLASS[mark]


def _flow_box(box: dict) -> str:
    """The tinted box behind a marked step; an unchanged step has none, so the lane lines stay whole."""
    return fill("flow_box.html", **{key: str(box[key]) for key in ("x", "y", "width", "height")})


def flow_picture(steps: list[dict], marks: list[str], lanes: list[str], label: str) -> str:
    """One side: the inline picture and the same steps as a list."""
    plan = flows.layout(steps, marks, lanes)
    body = []
    for head in plan["heads"]:
        x = head["x"]
        body.append(fill("flow_lifeline.html", x=str(x), y1=str(head["height"]), y2=str(plan["height"])))
        first = (head["height"] - len(head["lines"]) * flows.LINE) / 2 + 15
        size = str(head["size"])
        lines = "".join(_runs(x, first + i * flows.LINE, runs) for i, runs in enumerate(head["lines"]))
        body.append(
            fill(
                "flow_head.html",
                x=str(round(x - head["width"] / 2, 1)),
                width=str(head["width"]),
                height=str(head["height"]),
                size=size,
                lines=lines,
            )
        )
    for box in plan["steps"]:
        middle = round(box["x"] + box["width"] / 2, 1)
        lines = "".join(
            _runs(middle, box["y"] + 17 + i * flows.LINE, runs) for i, runs in enumerate(box["lines"])
        )
        way = 1 if box["to"] > box["from"] else -1
        tip, arrow = box["to"] - way, box["arrow"]
        body.append(
            fill(
                "flow_step.html",
                **{"class": _mark_class(box["mark"])},
                box=_flow_box(box) if box["mark"] else "",
                lines=lines,
                back=" fl-back" if box["back"] else "",
                **{"from": str(box["from"])},
                arrow=str(arrow),
                end=str(round(tip - 8 * way, 1)),
                to=str(round(tip, 1)),
                barb=str(round(tip - 11 * way, 1)),
                upper=str(arrow - 7),
                lower=str(arrow + 7),
                radius=str(flows.RADIUS),
                base=str(arrow + 5),
                number=str(box["number"]),
            )
        )
    items = []
    for step, mark in zip(steps, marks, strict=True):
        lead = f"{mark}: " if mark else ""
        when = f"when {step['when']}: " if step.get("when") else ""
        items.append(
            fill(
                "flow_item.html",
                **{"class": _mark_class(mark)},
                head=esc(f"{lead}{step['from']} → {step['to']}"),
                text=esc(when + step["text"]),
            )
        )
    return fill(
        "flow_picture.html",
        width=str(flows.WIDTH),
        height=str(plan["height"]),
        label=esc(label),
        body="".join(body),
        items="".join(items),
    )


def flow_missing(notes: dict | None, repo: dict) -> str:
    """The conditions a side's words leave out, the first few open, and the names with none listed."""
    if not notes:
        return ""
    items = []
    for d in notes.get("missing") or []:
        # File and lines only, as in the panel: a signature takes three lines on a phone.
        at = fill("at_cite.html", cite=cite({**d["citation"], "function": None}, repo))
        items.append(fill("flow_condition.html", condition=esc(d["condition"]), at=at))
    out = ""
    if items:
        more = ""
        if rest := items[FLOW_SHOWN:]:
            more = fill("flow_more.html", label=esc(f"{len(rest)} more"), items="".join(rest))
        out = fill("flow_missing.html", items="".join(items[:FLOW_SHOWN]), more=more)
    if names := notes.get("unlisted"):
        out += fill("flow_unlisted.html", names=esc(", ".join(names)))
    return out


def _flow_steps(flow: object, side: str) -> list[dict]:
    """The steps of one side, refused when the renderer cannot draw them."""
    steps = flow.get(side) if isinstance(flow, dict) else None
    if not isinstance(steps, list) or not all(
        isinstance(s, dict)
        and all(isinstance(s.get(k), str) and s[k] for k in ("from", "to", "text"))
        and isinstance(s.get("when", ""), str)
        for s in steps
    ):
        raise ReportError(f"flow.{side}: each step needs from, to and text")
    return steps


def flow_html(report: dict) -> str:
    """The before and after fold, the line saying it was left out, or nothing."""
    flow = report.get("flow")
    if flow is None:
        return fill("flow_omitted.html") if report.get("flow_omitted") is True else ""
    before, after = _flow_steps(flow, "before"), _flow_steps(flow, "after")
    lanes = flows.lane_order(before, after)
    old, new = flows.marks(before, after)
    trigger = str(flow.get("trigger") or "")
    sides = {}
    for key, title, steps, marks, empty in (
        ("before", "Before", before, old, "Nothing ran here before"),
        ("after", "After this change", after, new, "This no longer runs"),
    ):
        if steps:
            body = flow_picture(steps, marks, lanes, f"{title}: {trigger} The steps are listed after it.")
        else:
            body = fill("flow_empty.html", text=esc(empty))
        body += flow_missing((report.get("flow_notes") or {}).get(key), report.get("repo") or {})
        sides[key] = fill("flow_side.html", title=esc(title), body=body)
    return fill("flow.html", trigger=esc(trigger), **sides)


def table_html(sec: dict, repo: dict) -> str:
    """A table section's table."""
    head = "".join(fill("th.html", text=esc(c)) for c in sec["columns"])
    rows = "".join(
        fill("tr.html", cells="".join(fill("td.html", text=rich(cell, repo)) for cell in row))
        for row in sec.get("rows") or []
    )
    cls = ""
    if sec.get("table_class"):
        cls = fill("class_attr.html", **{"class": _kind(sec["table_class"], "table_class")})
    return fill("table.html", table_class=cls, head=head, rows=rows)


def section_html(sec: dict, report: dict, repo: dict) -> str:
    """One section of the page: the functions in the open, any other section as a fold."""
    kind = sec.get("type")
    extra, intro_template = "", "intro_sub.html"
    if kind == "table":
        body = table_html(sec, repo)
        intro_template = "intro_p.html"
    elif kind == "functions":
        extra = " browse"
        body = functions_section(report, repo)
    elif kind == "text":
        body = fill("intro_p.html", text=rich(sec.get("text"), repo))
    else:
        raise ReportError(f"unknown section type {kind!r}")
    intro = fill(intro_template, text=rich(sec["intro"], repo)) if sec.get("intro") else ""
    heading = sec.get("heading")
    if kind == "functions" and heading == "Changed functions":
        heading = "Changed code"
    if kind == "functions":
        return fill("section.html", extra_class=extra, heading=esc(heading), intro=intro, body=body)
    open_ = " open" if sec.get("open") else ""
    return fill("section_fold.html", open=open_, heading=esc(heading), intro=intro, body=body)


# ---------------------------------------------------------------- rail


def rail_block(block: dict, repo: dict) -> str:
    """One block of a side panel."""
    ((kind, value),) = block.items()
    if kind == "p":
        return fill("panel_p.html", content=rich(value, repo))
    if kind == "facts":
        items = "".join(fill("fact.html", label=esc(k), text=rich(v, repo)) for k, v in value)
        return fill("facts.html", items=items)
    raise ReportError(f"unknown rail block {kind!r}")


def panel_html(panel: dict, repo: dict) -> str:
    """One side panel."""
    return fill(
        "panel.html",
        heading=esc(panel["heading"]),
        blocks="".join(rail_block(b, repo) for b in panel.get("blocks") or []),
    )


# ---------------------------------------------------------------- page


def tbar_right(report: dict) -> str:
    """The range of the run, shown after the project."""
    return str((report.get("run") or {}).get("id") or "")


def usage_text(run: dict) -> str:
    """The footer line for the explainer's own use: what was measured, or unmeasured."""
    use = run.get("usage") or {}
    parts = []
    if "total_tokens" in use:
        parts.append(f"{use['total_tokens']:,} tokens")
    if "tool_uses" in use:
        parts.append(_plural(use["tool_uses"], "tool call"))
    if "duration_ms" in use:
        parts.append(f"{use['duration_ms'] / 1000:.0f} s")
    if "cost_usd" in use:
        parts.append(f"${use['cost_usd']:.2f}")
    return "Explainer use: " + (", ".join(parts) or "unmeasured")


def coverage_html(skipped: list[dict]) -> str:
    """The files the report does not explain: a visible heading with their count, then the list."""
    if not skipped:
        return ""
    count = _plural(len(skipped), "file")
    items = "".join(
        fill("skipped_item.html", file=esc(item["file"]), reason=esc(item["reason"])) for item in skipped
    )
    template = "skipped.html" if len(skipped) <= SKIPPED_SHOWN else "skipped_fold.html"
    return fill(template, count=esc(count), items=items)


def summary_size(summary: object) -> str:
    """A class suffix that sets a long summary in a smaller size; the text is never cut."""
    length = len(str(summary or ""))
    return " xlong" if length > 220 else " long" if length > 90 else ""


def render_one(
    report: dict, *, show_skipped: bool = True, first: list[tuple[bool, str]] | None = None
) -> str:
    """Render report (already parsed from report.json) to one HTML page."""
    repo = report.get("repo") or {}
    ids = [r["id"] for r in report.get("rules") or []]
    if len(set(ids)) != len(ids):
        raise ReportError("duplicate rule id")
    page = report.get("page") or {}
    counts = " · ".join(
        fill("count.html", value=esc(c["value"]), label=esc(c["label"])) for c in report.get("counts") or []
    )
    note = fill("note.html", text=rich(report.get("note"), repo)) if report.get("note") else ""
    # The bar above already names the tool, so the line starts at the project.
    left = str(page.get("tbar_left") or report.get("project") or "").removeprefix("code-manifest · ")
    kicker = " · ".join(x for x in (left, tbar_right(report)) if x)
    summary = report.get("summary")
    hero = fill(
        "hero.html", kicker=esc(kicker), size=summary_size(summary), summary=esc(summary), counts=counts
    )
    sections = "".join(section_html(s, report, repo) for s in report.get("sections") or [])
    lines = [rich(x, repo) for x in report.get("footer") or []]
    lines.append(esc(usage_text(report.get("run") or {})))
    if copied := (report.get("run") or {}).get("copied"):
        lines.append(esc(say("foot_copied", same=copied.get("same"), of=copied.get("of"))))
    foot = fill("foot.html", lines="".join(fill("foot_line.html", text=x) for x in lines))
    link = page.get("header_link")
    header_link = ""
    if link and safe_href(link.get("href")):
        header_link = fill("header_link.html", href=esc(link["href"]), text=esc(link.get("text")))
    description = page.get("description")
    page_html = fill(
        "page.html",
        title=esc(page.get("title") or f"Code manifest: {report.get('project', '')}"),
        meta_description=fill("meta_description.html", content=esc(description)) if description else "",
        # The flow's styles travel only with a flow, so other pages do not change.
        css=_template("styles.css") + (_template("flow.css") if report.get("flow") is not None else ""),
        word=esc(page.get("word") or "report"),
        header_link=header_link,
        aria_label=esc(page.get("aria_label") or "What this change does"),
        hero=hero,
        gold=gold_html(look_first(report.get("rules") or [], repo) if first is None else first),
        flow=flow_html(report),
        coverage=coverage_html(((report.get("run") or {}).get("skipped") or []) if show_skipped else []),
        note=note,
        files=files_html(report.get("rules") or []),
        sections=sections,
        foot=foot,
        rail="".join(panel_html(p, repo) for p in report.get("rail") or []),
    )
    try:
        page_html.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ReportError(f"report text is not valid Unicode ({exc.reason})") from exc
    return page_html


def page_name(files: list[str]) -> dict[str, str]:
    """A page file name per source file for a split report, unique after slugging."""
    names: dict[str, str] = {}
    for f in files:
        base = "report-" + (slug(f)[:80].strip("-") or "changes")
        name, n = base, 1
        while name + ".html" in names.values():
            n += 1
            name = f"{base}-{n}"
        names[f] = name + ".html"
    return names


def link_cell(href: str, text: str) -> list:
    """A table cell holding one link."""
    return [{"link": {"href": href, "text": text}}]


def file_page(report: dict, name: str, rules: list[dict]) -> dict:
    """The report of one file of a split report: its functions, a link back to the index."""
    n = sum(1 for r in rules if not folded(r))
    page = {**(report.get("page") or {}), "header_link": {"href": INDEX_PAGE, "text": "All files"}}
    page["tbar_left"] = f"code-manifest · {report.get('project', '')} · {name}"
    return {
        **report,
        "summary": f"{name}: {_plural(len(rules), 'function')}, {n} with a behaviour change.",
        "note": None,
        "counts": [
            {"label": "Behaviour changes", "value": n},
            {"label": "Behaviour unchanged", "value": len(rules) - n},
        ],
        "flow": None,
        "flow_notes": None,
        "flow_omitted": False,
        "rules": rules,
        "sections": [{"type": "functions", "heading": name}],
        "rail": [],
        "page": page,
    }


def index_cell(href: str, rule: dict) -> list:
    """A function's cell in a split report's index, named as its closed row: the title, the code name under it."""
    title, name, _ = shown_names(rule)
    return [*link_cell(href, title), *([{"ccode": name}] if name else [])]


def index_sections(report: dict, files: dict[str, list[dict]], names: dict[str, str]) -> list[dict]:
    """The sections of a split report's index: its own non-function sections, then two tables of links."""
    keep = [s for s in report.get("sections") or [] if s.get("type") != "functions"]
    shown = [
        [
            index_cell(f"{names[f]}#{quote(r['id'], safe='')}", r),
            r.get("status_label") or r["status"],
        ]
        for f, rs in files.items()
        for r in rs
        if not folded(r)
    ]
    rows = [
        [
            link_cell(names[f], f),
            str(len(rs)),
            str(sum(1 for r in rs if not folded(r))),
            str(sum(1 for r in rs if folded(r))),
        ]
        for f, rs in files.items()
    ]
    return [
        *keep,
        {
            "type": "table",
            "open": True,
            "heading": f"Functions with a behaviour change ({len(shown)})",
            "columns": ["Function", "Status"],
            "rows": shown,
        },
        {
            "type": "table",
            "open": True,
            "heading": f"Files ({len(files)})",
            "intro": f"{_plural(len(report['rules']), 'function')} in all; each file has its own page.",
            "columns": ["File", "Functions", "Behaviour changes", "Behaviour unchanged"],
            "rows": rows,
        },
    ]


def render_pages(report: dict) -> dict[str, str]:
    """Every page of a report by file name: report.html alone, or an index plus a page per file above SPLIT_ABOVE."""
    rules = report.get("rules") or []
    if len(rules) <= SPLIT_ABOVE:
        return {INDEX_PAGE: render_one(report)}
    ids = [r["id"] for r in rules]
    if len(set(ids)) != len(ids):
        raise ReportError("duplicate rule id")
    files = by_file(rules)
    names = page_name(list(files))
    # The index lists files, not functions: the panel and every other link lands on a file page.
    index = {**report, "rules": [], "sections": index_sections(report, files, names)}
    pages = {INDEX_PAGE: render_one(index, first=look_first(rules, report.get("repo") or {}, names))}
    for f, rs in files.items():
        pages[names[f]] = render_one(file_page(report, f, rs), show_skipped=False)
    return pages


def render(report: dict) -> str:
    """Render report to its first page: the whole page, or the index when the report is split."""
    return render_pages(report)[INDEX_PAGE]


def main(argv: list[str] | None = None) -> int:
    """Command line: render a report.json file to an HTML file."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: python -m code_manifest.render report.json out.html", file=sys.stderr)
        return 2
    try:
        report = json.loads(Path(args[0]).read_bytes().decode("utf-8"))
        pages = {k: v.encode("utf-8") for k, v in render_pages(report).items()}
    except UnicodeError as exc:
        print(f"report error: not valid UTF-8 text ({exc.reason})", file=sys.stderr)
        return 1
    except (ReportError, json.JSONDecodeError) as exc:
        print(f"report error: {exc}", file=sys.stderr)
        return 1
    out = Path(args[1])
    for name, page in pages.items():
        (out if name == INDEX_PAGE else out.parent / name).write_bytes(page)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
