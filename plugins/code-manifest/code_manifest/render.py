"""Render a report.json (see report_schema.json) to a code-manifest HTML page."""

from __future__ import annotations

import html
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlparse

from . import __version__, outfile
from . import flow as flows
from .check import REWRITTEN
from .doors import kinds_said, looked
from .impact import entry_parts
from .pairing import also_needs, pair_conditions, plain, test_of
from .settings import holds_jobs, proves_little
from .text import say
from .visible import written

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
# Plain words for a decision's mode; a mode not listed is printed as it is.
_MODE_WORDS = json.loads((Path(__file__).parent / "data" / "mode_words.json").read_text(encoding="utf-8"))
# "Look at this first": the order of its kinds of line, and how many stand open.
_FRONT = json.loads((Path(__file__).parent / "data" / "front.json").read_text(encoding="utf-8"))
GOLD_SHOWN = _FRONT["shown"]
_DOORS = json.loads((Path(__file__).parent / "data" / "doors.json").read_text(encoding="utf-8"))
DOOR_SENTENCES = _DOORS["sentences"]
DOORS_HELD = frozenset(_DOORS["held"]["kinds"])
DOORS_SHOWN = _DOORS["limits"]["shown"]
# Ids the page gives itself; a rule may not take one.
RESERVED_IDS = ("all", "start", "flow", "summary", "doors")
_TEST_FILE = re.compile(r"(?:_test\.go|\.(?:test|spec)\.[cm]?[jt]sx?)$")
SKIPPED_SHOWN = 5
# The most changed places, and the most line ranges of one, that are written out under Not explained.
UNNAMED_WRITTEN = 200
RANGES_WRITTEN = 50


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
    """HTML-escape a value for text or a quoted attribute, with every unseen character written out."""
    return html.escape("" if value is None else written(str(value)), quote=True)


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


def entry_tag(rule: dict) -> str:
    """An entry's tag: its status, or the other name of its renamed file."""
    if renamed := rule.get("renamed"):
        word, name = (
            ("Renamed from", renamed["from"]) if "from" in renamed else ("Renamed to", renamed.get("to"))
        )
        return fill("tag.html", kind="changed", label=esc(f"{word} {name}"))
    return status_tag(rule["status"], rule.get("status_label"))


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
    if c.get("start_line") is None or {".", ".."} & set(str(c["file"]).split("/")):
        return None
    start, end = c["start_line"], c.get("end_line")
    anchor = f"L{start}" if end in (None, start) else f"L{start}-L{end}"
    url = (
        template.replace("{commit}", quote(str(c["commit"]), safe=""))
        .replace("{file}", quote(str(c["file"]), safe="/"))
        .replace("{lines}", anchor)
    )
    return safe_href(url)


def sr(text: str) -> str:
    """Text the page does not draw, kept for a screen reader, a copy and find."""
    return fill("sr.html", text=esc(text)) if text else ""


def cite(c: dict, repo: dict, own: str = "", whole: bool = False) -> str:
    """A citation as a link to its file line at its commit, or as plain text when there is no safe link.

    The file name and lines are drawn; the folders are there but not drawn, and so is the function when it
    is own, the one the citation stands under. With whole, the folders are drawn too.
    """
    full = cite_text(c)
    short = cite_text({**c, "function": None})
    folder = str(c["file"])[: str(c["file"]).rfind("/") + 1]
    rest = full[len(short) :]
    function = str(c.get("function") or "").rstrip().removesuffix("{").rstrip()
    ours = own and (function == own or own.endswith("." + function))
    text = (esc if whole else sr)(folder) + esc(short[len(folder) :]) + (sr(rest) if ours else esc(rest))
    href = cite_url(c, repo)
    if href:
        return fill("cite.html", href=esc(href), text=text)
    return fill("cite_plain.html", text=text)


# ---------------------------------------------------------------- rich text

_WRAP = {"code": "code", "b": "b", "strong": "strong"}
_SPAN = {"sub": "sub", "at": "at", "tw": "tw", "arr": "arr", "ccode": "ccode"}


def prose(value: object) -> str:
    """HTML-escape a prose field, then show each closed pair of backticks on one line as code."""
    return flows.BACKTICKED.sub(lambda m: fill("inline_wrap.html", tag="code", text=m[1]), esc(value))


def rich(items: object, repo: dict) -> str:
    """Render inline text: a string, or a list of strings and one-key objects.

    A citation is kept apart from the words beside it by a space.
    """
    if items is None:
        return ""
    if isinstance(items, str):
        return prose(items)
    out: list[str] = []
    last, cited = " ", False
    for item in items:
        if isinstance(item, str):
            if cited and (item[:1].isalnum() or item[:1] in ("`", '"', "“")):
                out.append(" ")
            out.append(prose(item))
            last, cited = item[-1:] or last, False if item else cited
            continue
        if not isinstance(item, dict) or len(item) != 1:
            raise ReportError(f"bad inline item {item!r}")
        ((key, value),) = item.items()
        if key == "cite" and not (last.isspace() or last in "(["):
            out.append(" ")
        last, cited = "x", key == "cite"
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
            text = prose(value.get("text"))
            out.append(fill("link.html", href=esc(href), text=text) if href else text)
        else:
            raise ReportError(f"unknown inline kind {key!r}")
    return "".join(out)


def labelled_p(template: str, item: dict | None) -> str:
    """A paragraph with an optional bold label, such as 'What it does.'"""
    if not item:
        return ""
    label = fill("label_b.html", label=esc(item["label"])) if item.get("label") else ""
    return fill(template, content=label + prose(item.get("text")))


# ---------------------------------------------------------------- outcomes and conditions


def outcome_target(target: object) -> str:
    """The outcome target, with a common opening word lower-cased and every other capital kept."""
    text = "" if target is None else str(target)
    if not text:
        return text
    word, sep, rest = text.partition(" ")
    if word.lower() in _OUTCOME_OPENERS:
        word = word.lower()
    return word + sep + rest


def outcome_text(o: dict) -> str:
    """An outcome as the page says it: the operation, then the target."""
    return " ".join(x for x in (o.get("operation"), outcome_target(o.get("target"))) if x)


def _flat(value: object) -> str:
    """A value as one line."""
    return " ".join(str(value or "").split())


def _outcome_key(o: dict) -> tuple[str, str]:
    """What makes two outcomes the same: operation and target, whatever their case and spacing."""
    return _flat(o.get("operation")).lower(), _flat(o.get("target")).lower()


def _condition_key(d: dict) -> str:
    """What makes two conditions the same: the quoted text."""
    return _flat(d.get("condition"))


def _moded_key(d: dict) -> tuple[str, str]:
    """A condition's quoted text and what a failing check does."""
    return _condition_key(d), str(d.get("mode") or "none")


def _listing_key(d: dict) -> tuple[str, str, str]:
    """Everything the page says about a condition."""
    return *_moded_key(d), _flat(d.get("effect"))


def pair_off(old: list, new: list, key) -> tuple[list[tuple], list, list]:
    """(pairs, only old, only new): items matched by key, one for one, so a repeat is counted."""
    spare: dict = {}
    for item in old:
        spare.setdefault(key(item), []).append(item)
    pairs, added = [], []
    for item in new:
        bucket = spare.get(key(item))
        if bucket:
            pairs.append((bucket.pop(0), item))
        else:
            added.append(item)
    taken = {id(a) for a, _ in pairs}
    return pairs, [item for item in old if id(item) not in taken], added


def compare_conditions(old: list, new: list) -> tuple[list, list, list, list]:
    """(same, changed, gone, new) conditions, matched by their quoted text, one for one.

    A pair is the same when its mode is too, however its effect is worded, and changed when the mode differs.
    Pairs that agree in every word are matched first, so a repeated condition takes its own partner.
    """
    exact, old, new = pair_off(old, new, _listing_key)
    worded, old, new = pair_off(old, new, _moded_key)
    changed, gone, added = pair_off(old, new, _condition_key)
    return exact + worded, changed, gone, added


def _lines(c: dict) -> int:
    return c.get("end_line", c["start_line"]) - c["start_line"]


def _same_code(old: dict, new: dict) -> bool:
    """True when two outcomes cite the same code: one was found, unmoved, as all the other cites."""
    for one, other in ((old, new), (new, old)):
        found, mine, c = one.get("found"), one.get("citation"), other.get("citation")
        here = found and mine and c and "moved" not in one and _lines(mine) == _lines(c)
        if here and (found["file"], found["start_line"]) == (c["file"], c["start_line"]):
            return True
    return False


def _cited_over(old: dict, new: list[dict]) -> bool:
    """True when a new outcome cites the line the old one's code was found on: it may be that line rewritten."""
    at = old["found"]
    return any(
        (c := n.get("citation"))
        and c["file"] == at["file"]
        and c["start_line"] <= at["start_line"] <= c.get("end_line", c["start_line"])
        for n in new
    )


def compare_outcomes(old: list, new: list) -> tuple[list, list, list, list]:
    """(same, changed, gone, new) outcomes.

    Changed: the only gone and only new one of an operation, or two of one operation about much the same thing.
    One whose lines the other version holds, and the diff left alone, is never a side of a change: not the
    "Was" and not the "Now".
    """
    same, gone, added = pair_off(old, new, _outcome_key)
    stood = [o for o in gone if "found" in o and not o.get("replaced", _cited_over(o, added))]
    gone = [o for o in gone if o not in stood]
    kept = [n for n in added if "found" in n and n.get("replaced") is False]
    added = [n for n in added if n not in kept]
    cited = []
    for old_one in list(gone):
        new_one = next((n for n in added if _same_code(old_one, n)), None)
        if new_one:
            cited.append((old_one, new_one))
            gone.remove(old_one)
            added.remove(new_one)
    gone_ops = Counter(_outcome_key(o)[0] for o in gone)
    added_ops = Counter(_outcome_key(o)[0] for o in added)
    lone = {op for op, n in gone_ops.items() if n == 1 and added_ops[op] == 1}
    news = {_outcome_key(o)[0]: o for o in added if _outcome_key(o)[0] in lone}
    changed = [(o, news[_outcome_key(o)[0]]) for o in gone if _outcome_key(o)[0] in lone]
    gone = [o for o in gone if _outcome_key(o)[0] not in lone]
    added = [o for o in added if _outcome_key(o)[0] not in lone]
    for old_one in list(gone):
        operation, target = _outcome_key(old_one)
        for new_one in added:
            other, said = _outcome_key(new_one)
            if other == operation and flows.half_shared(target, said):
                changed.append((old_one, new_one))
                gone.remove(old_one)
                added.remove(new_one)
                break
    return same, cited + changed, gone + stood, added + kept


def gone_word(rule: dict, o: dict) -> str:
    """ "Gone" for an old outcome only when nothing can have taken its place, else "Before".

    Save says whether new lines stand where its lines stood. An earlier report does not, so there an entry
    some of whose old code still stands was edited in place, and what took the line's place cannot be told.
    """
    before = rule.get("before") or {}
    stands = any("found" in x for x in (*(before.get("decisions") or []), *(before.get("outcomes") or [])))
    taken = o.get("replaced", stands)
    return "Before" if taken and rule["status"] != "missing" else "Gone"


def still_there(outcomes: list, others: list, way_changed: bool = False) -> tuple[list, list]:
    """(to report, standing): an outcome of one side whose lines the other side holds too stands.

    Not when others, all the other side lists, has one of its operation, nor when a condition on the way
    changed: its lines may have been there, doing less. Lines that moved stand whatever is listed, and so
    does a new line the diff left alone, unless the way to it changed.
    """
    listed = {_outcome_key(o)[0] for o in others}
    standing = [
        o
        for o in outcomes
        if "found" in o
        and (
            "moved" in o
            or not (way_changed or (o.get("replaced") is not False and _outcome_key(o)[0] in listed))
        )
    ]
    return [o for o in outcomes if o not in standing], standing


@dataclass(frozen=True)
class Entry:
    """What the rows of one entry share."""

    repo: dict
    # The function's name in the code, which its citations need not repeat.
    own: str
    test: bool

    def cite(self, item: dict) -> str:
        """The item's citation, or nothing."""
        return cite(item["citation"], self.repo, self.own) if item.get("citation") else ""

    def condition(self, d: dict, *, check: bool = False) -> str:
        """A quoted condition, its effect and what its mode means.

        A Check row already says that a failing check stops the test, so it leaves those words out.
        """
        mode = d.get("mode")
        words = _MODE_WORDS.get(mode, mode) if mode else ""
        stop = ""
        if words and not (check and mode == "closed"):
            stop = fill("stop.html", **{"class": " err" if mode == "closed" else "", "text": esc(words)})
        effect = fill("effect.html", text=prose(d["effect"])) if d.get("effect") else ""
        return fill("condition.html", condition=esc(d.get("condition")), effect=effect, stop=stop)

    def both_effects(self, old: dict, new: dict) -> str:
        """One condition whose effect is worded two ways: the code once, then both sentences."""
        halves = "".join(
            fill("was_now.html", key=key, word=word, body=prose(d.get("effect")))
            for key, word, d in (("was", "Before", old), ("now", "Now", new))
            if d.get("effect")
        )
        return self.condition({**new, "effect": None}) + halves


def row(kind: str, label: str, body: str, cites: str) -> str:
    """One row of a list: its chip, what it says and where."""
    return fill("row.html", **{"class": kind, "label": esc(label), "body": body, "cites": cites})


def _was_now(was: str, now: str) -> str:
    """A changed row's two halves."""
    return fill("was_now.html", key="was", word="Was", body=was) + fill(
        "was_now.html", key="now", word="Now", body=now
    )


def _cite_at(entry: Entry, item: dict, word: str) -> str:
    """Where one side of a row is, named."""
    return fill("cite_at.html", word=word, cite=entry.cite(item)) if item.get("citation") else ""


def _still(entry: Entry, item: dict, body: str, kind: str) -> str:
    """A line listed on one side only that the other version holds too, where it was or elsewhere."""
    other = {"citation": item["found"]}
    old, new = (item, other) if kind == "gone" else (other, item)
    label = "Still there" if kind == "gone" else "Already there before"
    if name := item.get("moved"):
        label = "Moved"
        body = fill(
            "moved.html", word="Moved to" if kind == "gone" else "Moved from", name=esc(name), body=body
        )
    return row("same", label, body, _two_cites(entry, old, new, ("before", "now")))


def _two_cites(entry: Entry, old: dict, new: dict, words: tuple[str, str]) -> str:
    """Where a row's two sides are, each named."""
    return "".join(_cite_at(entry, item, word) for word, item in zip(words, (old, new), strict=True))


def _lists(headed: list[tuple[str, list[str]]]) -> str:
    """Each non-empty list under its heading."""
    return "".join(
        fill("lh.html", text=esc(heading)) + fill("rows.html", items="".join(rows))
        for heading, rows in headed
        if rows
    )


def unproven(item: dict) -> bool:
    """True when the other version holds the line but that does not show the same still happens.

    So it is in a settings or text file unless its whole block is unchanged; a line that moved is said to have moved.
    """
    c = item.get("citation") or item["found"]
    return "moved" not in item and not item.get("held") and proves_little(c["file"])


def listed_now(rule: dict, entry: Entry) -> str:
    """The conditions and outcomes of a function with nothing listed to compare them with."""
    label = {"new": "New", "changed": "Now"}.get(rule["status"], "Now")
    check = entry.test
    conditions = [
        _still(entry, d, entry.condition(d, check=check), "new")
        if "moved" in d
        else row(
            "check" if check else "new",
            "Check" if check else label,
            entry.condition(d, check=check),
            entry.cite(d),
        )
        for d in rule.get("decisions") or []
    ]
    outcomes = [
        _still(entry, o, prose(outcome_text(o)), "new")
        if "moved" in o
        else row("new", "Does", prose(outcome_text(o)), entry.cite(o))
        for o in rule.get("outcomes") or []
    ]
    return _lists(
        [
            ("What the test checks" if check else "Conditions", conditions),
            ("What it does, step by step", outcomes),
        ]
    )


def one_row(gone: list[dict], new: list[dict]) -> list[dict]:
    """The new conditions without those whose test stands on the gone side: one condition, one row."""
    stands = {test_of(d.get("condition") or "") for d in gone if "found" in d}
    return [d for d in new if test_of(d.get("condition") or "") not in stands]


def way_changed(rule: dict) -> bool:
    """True when a condition on the way differs: one is new or written again, or one like a standing one is gone.

    A gone condition that resembles one still there is not shown as rewritten, yet the lines it held may now
    run when they did not.
    """
    old = (rule.get("before") or {}).get("decisions") or []
    _, changed, _, added = compare_conditions(old, rule.get("decisions") or [])
    gone, new = _gone_new(rule)
    alike = pair_conditions(gone, [{k: v for k, v in d.items() if k != "found"} for d in new])[0]
    return bool(changed or any("found" not in d for d in added) or alike)


def differences(rule: dict, before: dict, entry: Entry) -> str:
    """What the listed lines show as different, then the ones listed the same before and now."""
    same_c, changed_c, gone_c, new_c = compare_conditions(
        before.get("decisions") or [], rule.get("decisions") or []
    )
    same_o, changed_o, gone_o, new_o = compare_outcomes(
        before.get("outcomes") or [], rule.get("outcomes") or []
    )
    cond, what = entry.condition, lambda o: prose(outcome_text(o))
    rewritten, gone_c, new_c = pair_conditions(gone_c, new_c)
    new_c = one_row(gone_c, new_c)
    diff, stands = [], []

    def keep(item: dict, body: str, kind: str) -> None:
        """A line found in the other version: still there, or only what one side had."""
        if unproven(item):
            word = "Before" if kind == "gone" else "Now"
            diff.append(row("same", word, body, entry.cite(item)))
        else:
            stands.append(_still(entry, item, body, kind))

    for olds, news in rewritten:
        body = _was_now("".join(map(cond, olds)), "".join(map(cond, news)))
        cites = _two_cites(entry, olds[0], news[0], ("was", "now"))
        cites += "".join(_cite_at(entry, item, "was") for item in olds[1:])
        cites += "".join(_cite_at(entry, item, "now") for item in news[1:])
        diff.append(row("chg", "Changed", body, cites))
    # A line that both versions hold is neither gone nor new, listed on one side or not.
    for items, kind, label, body in (
        (gone_c, "gone", "Gone", cond),
        (new_c, "new", "New", cond),
    ):
        diff += [row(kind, label, body(d), entry.cite(d)) for d in items if "found" not in d]
        for d in items:
            if "found" in d:
                keep(d, body(d), kind)
    for changed, body in ((changed_c, cond), (changed_o, what)):
        diff += [
            row("chg", "Changed", _was_now(body(a), body(b)), _two_cites(entry, a, b, ("was", "now")))
            for a, b in changed
        ]
    # A line the new file holds is still there, whatever else the entry lists.
    gone_o, stood_gone = still_there(gone_o, [])
    new_o, stood_new = still_there(new_o, before.get("outcomes") or [], way_changed(rule))
    for items, stood, kind, label in ((gone_o, stood_gone, "gone", "Gone"), (new_o, stood_new, "new", "New")):
        for o in items:
            word = gone_word(rule, o) if kind == "gone" else label
            diff.append(row("same" if word == "Before" else kind, word, what(o), entry.cite(o)))
        for o in stood:
            keep(o, what(o), kind)
    same, reworded = [], 0
    for old, new in same_c:
        differs = _flat(old.get("effect")) != _flat(new.get("effect"))
        reworded += differs
        body = entry.both_effects(old, new) if differs else cond(new)
        same.append(row("same", "Same", body, _two_cites(entry, old, new, ("before", "now"))))
    same += [row("same", "Same", what(b), _two_cites(entry, a, b, ("before", "now"))) for a, b in same_o]
    same += stands
    if not diff and not same:
        return ""
    out = _lists([("What is different", diff)])
    if not diff:
        out = fill("lh.html", text="What is different") + fill(
            "intro_p.html", text="No listed condition or outcome differs."
        )
    if same:
        label = f"{len(same)} listed the same before and now"
        if stands:
            label = f"{len(same)} with the same code before and now"
        if reworded:
            label = f"{len(same)} with the same code before and now ({reworded} described differently)"
        out += fill("same_fold.html", label=esc(label), rows=fill("rows.html", items="".join(same)))
    return out


def capital(text: str) -> str:
    """The text with a capital first letter, unless its first word may be a name in the code."""
    word = text.partition(" ")[0]
    return text[0].upper() + text[1:] if word.isalpha() and word.islower() else text


def _heading_label(item: dict, default: str) -> str:
    """A labelled text's label as a heading: its closing full stop is kept but not drawn."""
    label = str(item.get("label") or "")
    if not label:
        return esc(default)
    return esc(label.removesuffix(".")) + sr("." if label.endswith(".") else "")


def panes_html(rule: dict) -> str:
    """Before and now side by side; one pane when nothing is said about before."""
    now = rule.get("explanation") or {}
    items = []
    before = ((rule.get("before") or {}).get("explanation") or {}).get("text")
    if before:
        # The pane is headed "Before", so a text that opens with the word does not say it twice.
        text = capital(re.sub(r"^\s*before,\s*", "", str(before), flags=re.IGNORECASE))
        items.append(fill("pane.html", **{"class": "was", "heading": "Before", "text": prose(text)}))
    default = "Now" if before else "What it does"
    items.append(
        fill(
            "pane.html",
            **{"class": "is", "heading": _heading_label(now, default), "text": prose(now.get("text"))},
        )
    )
    return fill("panes.html", one="" if before else " one", items="".join(items))


def code_where(name: str, file: str) -> str:
    """The function and its file; the name alone when the entry point names no file."""
    if name == file:
        return fill("codename.html", text=esc(name))
    return fill("where.html", name=esc(name), file=esc(file)).rstrip("\n")


def entry_html(rule: dict, repo: dict, n: int, test: bool) -> str:
    """One function: status, title and place, before and now, example, what differs, then the quiet rows."""
    title, _, _ = shown_names(rule)
    name, file = code_name(rule), rule_file(rule)
    entry = Entry(repo, name, test)
    tags = entry_tag(rule)
    if folded(rule):
        tags += " " + fill("inline_span.html", **{"class": "quiet", "text": "Behaviour unchanged"})
    before = rule.get("before") or {}
    compared = before.get("decisions") or before.get("outcomes")
    return fill(
        "entry.html",
        tags=tags,
        heading=fill("view_title.html", **{"class": "dt", "n": str(n), "text": prose(title)}),
        where=code_where(name, file),
        panes=panes_html(rule),
        example=labelled_p("example.html", rule.get("example")),
        lists=differences(rule, before, entry) if compared else listed_now(rule, entry),
        id=esc(rule["id"]),
        entry=esc(rule["entry_point"]),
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
    if parts := entry_parts(rule):
        return parts[1]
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
# Above this many entries, the ones a reader rarely opens are one closed line per file.
FOLD_ABOVE = 40
SPLIT_ABOVE = 150
INDEX_PAGE = "code-manifest-report.html"  # the tool's name first: other tools write a report.html too


def area_of(rule: dict) -> str:
    """The page group of a rule: its area, else the file named in its entry point."""
    if rule.get("area"):
        return rule["area"]
    if parts := entry_parts(rule):
        return parts[1]
    return rule["entry_point"].rsplit("(", 1)[-1].rstrip(")") or "Changes"


def folded(rule: dict) -> bool:
    """True when the explainer set the rule's behaviour field to unchanged (a changed function only)."""
    return rule["status"] == "changed" and rule.get("behaviour") == "unchanged"


def minor_kind(rule: dict) -> str:
    """What a large report folds an entry as: a fixture, a test, a version number; else nothing."""
    file = rule_file(rule)
    if "fixtures" in re.split(r"[\\/]", file)[:-1]:
        return "fixture entry"
    if is_test_area(file):
        return "test entry"
    return "version number" if rule.get("minor") == "version" else ""


def fold_label(rules: list[dict]) -> tuple[str, str]:
    """(name, count) of a file's closed line in the panel."""
    if all(folded(r) for r in rules):
        return "Behaviour unchanged", _plural(len(rules), "function")
    kinds = Counter(minor_kind(r) or "other" for r in rules)
    one = len(kinds) == 1 and "other" not in kinds
    if not one:
        return "Folded", f"{len(rules)} entries"
    ((kind, n),) = kinds.items()
    return "Folded", f"{n} {kind}" if n == 1 else f"{n} {kind[:-1]}ies" if kind.endswith(
        "y"
    ) else f"{n} {kind}s"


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


def front_said(explanation: object) -> str:
    """What the front says of an explanation: its first sentence, or all of it after a check rewrote it."""
    given = explanation if isinstance(explanation, dict) else {}
    text = given.get("text")
    return " ".join(str(text or "").split()) if given.get(REWRITTEN) else first_sentence(text)


def code_name(rule: dict) -> str:
    """The function's name in the code: the entry point without its file and without an opening brace."""
    parts = entry_parts(rule)
    name = parts[0] if parts else str(rule.get("entry_point") or "")
    return name.rstrip().removesuffix("{").rstrip()


def shown_names(rule: dict) -> tuple[str, str, bool]:
    """(headline, code name to put under it, whether the title only repeats the function's own name)."""
    name = code_name(rule)
    title = str(rule.get("title") or "").strip()
    own = title.strip("`").removesuffix("()") in ("", name, name.rsplit(".", 1)[-1])
    return title or name, "" if title in ("", name) else name, own


def code_html(name: str) -> str:
    """The small code name under a headline, or nothing."""
    return fill("codename.html", text=esc(name)) if name else ""


def is_test_area(name: str) -> bool:
    """True when an area is a test file: a file under a tests or test folder, or one the tools name so.

    A Python name alone cannot tell test_runner.py or latest_test.py (source) from test_floor.py (a test).
    Go's "_test.go" and the ".test." and ".spec." of JavaScript are what their test runners read.
    """
    *folders, file = re.split(r"[\\/]", name)
    return bool({"tests", "test"} & set(folders)) or bool(_TEST_FILE.search(file))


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


# ---------------------------------------------------------------- look at this first


def gold_fact(what: str, citation: dict | None, repo: dict) -> str:
    """One line of the panel; its citation shows the file and lines, the function being named above it."""
    at = fill("at_cite.html", cite=cite({**citation, "function": None}, repo)) if citation else ""
    return fill("gold_fact.html", what=what, at=at)


def rule_facts(rule: dict, repo: dict, known: frozenset = frozenset()) -> list[tuple[str, str]]:
    """The lines a function's change gives the panel, as (kind, line), from its listed fields.

    known holds the tests the report lists before: one of them in a new place is not a new condition.
    """
    before = rule.get("before") or {}
    facts: list[tuple[str, str]] = []

    def add(kind: str, what: str, citation: dict | None) -> None:
        facts.append((kind, gold_fact(what, citation, repo)))

    for s in rule.get("settings") or []:
        add(s["kind"], setting_line(s), s["citation"])

    def did(mark: str, o: dict) -> str:
        return fill("gold_reach.html", mark=mark, text=prose(outcome_text(o)))

    if rule["status"] == "missing":
        if "renamed" in rule:
            return []
        conditions = before.get("decisions") or []
        had = f" It had {_plural(len(conditions), 'condition')}." if conditions else ""
        cited = [x["citation"] for x in (*conditions, *(before.get("outcomes") or [])) if x.get("citation")]
        word = "Code removed." if rule.get("not_function") else "Function removed."
        kind = "gone" if conditions or not rule.get("not_function") else "other"
        line = esc(word + had)
        # "Code removed" names nothing; what the lines did says more.
        said = front_said(before.get("explanation"))
        if rule.get("not_function") and said:
            said = capital(re.sub(r"^before,\s*", "", said, flags=re.IGNORECASE))
            line = fill("gold_reach.html", mark="Before", text=prose(said))
        add(kind, line, cited[0] if cited else None)
        return facts
    old = before.get("outcomes") or []
    _, changed, gone_o, added = compare_outcomes(old, rule.get("outcomes") or [])
    added = still_there(added, old, way_changed(rule))[0]
    for o in still_there(gone_o, [])[0]:
        add(
            "effect" if _outcome_key(o)[0] in _REACH_OPERATIONS else "other",
            did(gone_word(rule, o), o),
            o.get("citation"),
        )
    for mark, o in [("Changed", b) for _, b in changed] + [("New", o) for o in added]:
        add("effect" if _outcome_key(o)[0] in _REACH_OPERATIONS else "other", did(mark, o), o.get("citation"))
    rewritten, gone, new = pair_conditions(*_gone_new(rule))
    for d in gone:
        if "found" not in d:
            add("gone", fill("gold_check.html", condition=esc(d.get("condition"))), d.get("citation"))
    for olds, news in rewritten:
        add("check", changed_check(olds, news), news[0].get("citation"))
    for d in one_row(gone, new):
        if "found" not in d and test_of(d.get("condition") or "") not in known:
            add(
                "condition",
                fill("gold_new.html", condition=esc(plain(d.get("condition") or ""))),
                d.get("citation"),
            )
    return facts


def setting_line(s: dict) -> str:
    """What the panel says of one changed line of a setting."""
    if "now" not in s:
        return fill("gold_check.html", condition=esc(s["was"]))
    if "was" not in s:
        return fill("gold_set.html", now=esc(s["now"]))
    return fill("gold_set_was.html", was=esc(s["was"]), now=esc(s["now"]))


def changed_check(olds: list[dict], news: list[dict]) -> str:
    """What the panel says of a condition written again."""
    was, now = olds[0].get("condition") or "", news[0].get("condition") or ""
    if len(olds) == 1 and (more := also_needs(was, now)):
        return fill("gold_needs.html", was=esc(plain(was)), more=esc(more))
    was = "</code>, <code>".join(esc(plain(d.get("condition") or "")) for d in olds)
    return fill("gold_was.html", was=was, now=esc(plain(now)))


def front_lines(rule: dict, repo: dict, known: frozenset) -> tuple[int, str]:
    """(rank, lines) of an entry, in the order of data/front.json: its best kind's place and its lines.

    Every line of a kind listed under "all" stands; with none, the first of the others. An entry with no
    listed difference says what it does now, in the explainer's first sentence.
    """
    facts = rule_facts(rule, repo, known)
    if not facts:
        said = front_said(rule.get("explanation"))
        facts = [("said", gold_fact(prose(said), None, repo))] if said else []
    if not facts:
        return len(_FRONT["kinds"]), ""

    def rank(kind: str) -> int:
        return _FRONT["kinds"].index(_FRONT["rank_as"].get(kind, kind))

    facts.sort(key=lambda f: rank(f[0]))
    # What was removed keeps the line that says so, beside the settings lines it had.
    every = rule["status"] == "missing" and "settings" in rule
    lines = [line for kind, line in facts if every or kind in _FRONT["all"]] or [facts[0][1]]
    return rank(facts[0][0]), "".join(lines)


def card_order(rule: dict, file: str) -> tuple[int, bool]:
    """Among cards of one rank: the earliest key group of its settings lines, then what says it publishes.

    A card with no settings line comes after those with one; a file or job says it publishes by a word of
    its name.
    """
    groups = [s["group"] for s in rule.get("settings") or [] if "group" in s]
    names = f"{file.rsplit('/', 1)[-1]} {code_name(rule)}".lower()
    publishes = bool(set(re.split(r"[^a-z]+", names)) & set(_FRONT["publishing"]))
    return min(groups, default=sys.maxsize), not publishes


def look_first(
    rules: list[dict], repo: dict, summary: object = "", pages: dict[str, str] | None = None
) -> list[tuple[bool, str, str, str]]:
    """The panel's entries, each as (of a document, link, entry, entry when open), most telling first: every entry that is not "Behaviour unchanged".

    Tests stand here only when the product has no change. Code stands before documents, then the kind of
    the line, then card_order, then how many of the summary's words the entry uses. pages maps a file to its
    page.
    """
    about = flows.content_words(str(summary or ""))
    known = frozenset(
        test_of(d.get("condition") or "")
        for r in rules
        for d in (r.get("before") or {}).get("decisions") or []
    )
    found: tuple[list, list] = ([], [])
    for area, group in ordered_areas(rules):
        for rule in group:
            if folded(rule) or (rule["status"] == "missing" and "renamed" in rule):
                continue
            file = rule_file(rule)
            rank, lines = front_lines(rule, repo, known)
            title, name, _ = shown_names(rule)
            href = f"{(pages or {}).get(area, '')}#{quote(rule['id'], safe='')}"
            sentence = prose(front_said(rule.get("explanation")))
            said_line = fill("gold_said.html", text=sentence) if sentence and sentence not in lines else ""
            entry, open_entry = (
                fill(
                    "gold_item.html",
                    href=esc(href),
                    title=prose(title),
                    code=code_html(name),
                    said=top,
                    facts=lines,
                )
                for top in ("", said_line)
            )
            said = f"{title} {(rule.get('explanation') or {}).get('text') or ''}"
            key = (
                file.endswith(tuple(_FRONT["documents"])),
                rank,
                *card_order(rule, file),
                -len(about & flows.content_words(said)),
            )
            found[is_test_area(area) or is_test_area(file)].append((key, (key[0], href, entry, open_entry)))
    return [entry for _, entry in sorted(found[0] or found[1], key=lambda e: e[0])]


def _gone_new(rule: dict) -> tuple[list, list]:
    """(old, new) conditions of an entry that no condition of the other side quotes."""
    old = (rule.get("before") or {}).get("decisions") or []
    _, _, gone, new = compare_conditions(old, rule.get("decisions") or [])
    return gone, new


def notice(sections: list[dict]) -> str:
    """What the report says of who notices, up to the first sentence that says what can now fail.

    Its first sentence when none does; nothing when it says that nobody notices.
    """
    words = _FRONT["notices"]
    found = next(
        (s for s in sections if str(s.get("heading") or "").strip().lower() in words["headings"]), None
    )
    text = (found or {}).get("text") or ""
    if isinstance(text, list):
        text = "".join(x if isinstance(x, str) else f"`{x['code']}`" if "code" in x else "" for x in text)
    said, rest = [], " ".join(text.split())
    while rest:
        said.append(first_sentence(rest))
        rest = rest[len(said[-1]) :].strip()
    if not said or said[0].lower().startswith(tuple(words["empty"])):
        return ""
    failing = next((n for n, s in enumerate(said) if any(w in s.lower() for w in words["fails"])), 0)
    return fill("gold_said.html", text=prose(" ".join(said[: failing + 1])))


def gold_html(entries: list[tuple[bool, str, str, str]], said: str = "") -> str:
    """The panel, or nothing when every entry is unchanged.

    Documents open it only when no code changed; the fold holds a few entries and then says how many more.
    """
    if not entries:
        return ""
    code = sum(1 for document, *_ in entries if not document)
    open_ = min(code or len(entries), _FRONT["shown"])
    shown = [entry for *_, entry in entries[:open_]]
    rest = [entry for _, _, entry, _ in entries[open_:]]
    more = ""
    if rest:
        listed = _FRONT["more"]
        left = ""
        if len(rest) > listed:
            text = f"{len(rest) - listed} more under the files in the list"
            left = fill("gold_rest.html", href=esc(entries[open_ + listed][1]), text=esc(text))
        more = fill(
            "gold_more.html",
            label=esc(f"{len(rest)} more"),
            items=fill("gold_list.html", items="".join(rest[:listed])),
            rest=left,
        )
    return fill("gold.html", notice=said, items=fill("gold_list.html", items="".join(shown)), more=more)


# ---------------------------------------------------------------- what the change opens or closes


def doors_html(found: object, repo: dict, skipped: int = 0) -> str:
    """The box of what the change opens or closes, as save read it; nothing for a report without one."""
    if not isinstance(found, dict):
        return ""
    items = [
        fill(
            "doors_item.html",
            move="new" if d.get("move") == "new" else "gone",
            sentence=esc(d.get("says") or DOOR_SENTENCES[d["door"]]),
            cite=cite(d["citation"], repo, whole="before" in d),
            before=" before: " + cite(d["before"], repo, whole=True) if "before" in d else "",
        )
        for d in found.get("found") or []
        if d.get("door") in DOOR_SENTENCES
    ]
    empty = "doors_empty"
    if (much := looked(found, skipped)) != "all":
        empty = "doors_unread" if much == "unread" else "doors_empty_scanned"
    body = fill("doors_note.html", text=esc(say(empty)))
    if items:
        body = fill("doors_list.html", items="".join(items[:DOORS_SHOWN]))
        if rest := items[DOORS_SHOWN:]:
            listed = fill("doors_list.html", items="".join(rest))
            body += fill("doors_more.html", label=esc(f"{len(rest)} more"), list=listed)
    notes = []
    if more := found.get("more"):
        notes.append(say("doors_more", count=more))
    if names := found.get("lines_only"):
        notes.append(say("doors_lines_only", files=_named(names)))
    if names := found.get("too_large"):
        notes.append(say("doors_too_large", files=_named(names)))
    if names := found.get("in_tests"):
        notes.append(say("doors_in_tests", files=_named(names)))
    if found.get("partly"):
        notes.append(say("doors_partly"))
    if kinds := found.get("unscanned"):
        notes.append(say("doors_unscanned", kinds=kinds_said(kinds)))
    if skipped:
        notes.append(say("doors_skipped", count=skipped))
    return fill(
        "doors.html",
        body=body,
        notes="".join(fill("doors_note.html", text=esc(n)) for n in notes),
        looked="".join(
            fill("doors_looked.html", text=esc(s))
            for door, s in DOOR_SENTENCES.items()
            if door not in DOORS_HELD
        ),
    )


def _named(names: list) -> str:
    """The first few file names, and how many more."""
    more = len(names) - SKIPPED_SHOWN
    return ", ".join(map(str, names[:SKIPPED_SHOWN])) + (f" and {more} more" if more > 0 else "")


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
    "Moved": " fl-changed",
    # The lines are there on both sides: coloured as a change, not as new or removed code.
    "Now runs": " fl-changed",
    "No longer runs": " fl-changed",
}
# A New or Gone step whose lines the diff does not touch, what it is called instead, and what that claims.
_RAN_MARKS = {
    "New": ("Now runs", "these lines are not new; only the after steps list this."),
    "Gone": ("No longer runs", "these lines are still there; only the before steps list this."),
}


def _mark_class(mark: str) -> str:
    """The colour class of a mark."""
    return _MARK_CLASS[mark]


def _flow_box(box: dict) -> str:
    """The tinted box behind a marked step; an unchanged step has none, so the lane lines stay whole."""
    return fill("flow_box.html", **{key: str(box[key]) for key in ("x", "y", "width", "height")})


def flow_picture(steps: list[dict], marks: list[str], lanes: list[str], label: str) -> str:
    """One side as an inline picture."""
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
    return fill(
        "flow_picture.html",
        width=str(flows.WIDTH),
        height=str(plan["height"]),
        label=esc(label),
        body="".join(body),
    )


def moved_labels(steps: list[dict], marks: list[str], others: list[dict], word: str) -> list[str]:
    """Each mark as the list writes it: a moved step names the function it went to or came from.

    A step its own function also has on the other side only changed its place there, and names none.
    """
    out = []
    for step, mark in zip(steps, marks, strict=True):
        callers = {o["from"] for o in others if o["to"] == step["to"]}
        names = set() if step["from"] in callers else callers
        out.append(f"{mark} {word} {names.pop()}" if mark == "Moved" and len(names) == 1 else mark)
    return out


def flow_list(steps: list[dict], marks: list[str], labels: list[str] | None = None) -> str:
    """One side's steps as a numbered list with their marks."""
    items = "".join(
        fill(
            "flow_item.html",
            **{"class": _mark_class(mark)},
            number=str(number),
            mark=fill("flow_mark.html", text=esc(label)) if mark else "",
            when=fill("flow_when.html", text=prose(step["when"])) if step.get("when") else "",
            text=prose(capital(step["text"])),
            lanes=esc(f"{step['from']} → {step['to']}"),
        )
        for number, (step, mark, label) in enumerate(zip(steps, marks, labels or marks, strict=True), 1)
    )
    return fill("flow_steps.html", items=items)


def flow_missing(notes: dict | None, repo: dict) -> str:
    """The conditions a side's words leave out, the first few open."""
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
    return out


def ran_marks(marks: list[str], unchanged: list[int]) -> tuple[list[str], str]:
    """One side's marks with New or Gone reworded for the numbered steps, and the line that says why."""
    out, used = list(marks), {}
    for n, mark in enumerate(marks, 1):
        if n in unchanged and mark in _RAN_MARKS:
            out[n - 1], claim = _RAN_MARKS[mark]
            used[out[n - 1]] = claim
    return out, "".join(fill("flow_ran.html", mark=mark, claim=esc(claim)) for mark, claim in used.items())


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


def named_jobs(before: list[dict], after: list[dict]) -> tuple[list[dict], list[dict]]:
    """Both sides' steps with a job called "job NAME": a job named "main" would read as the branch."""
    jobs = {
        s["from"]
        for s in (*before, *after)
        if s["from"] not in flows.OUTSIDE and holds_jobs(str((s.get("citation") or {}).get("file") or ""))
    }
    names = {name: f"job {name}" for name in jobs if not name.startswith("job ")}
    return tuple(
        [{**s, "from": names.get(s["from"], s["from"]), "to": names.get(s["to"], s["to"])} for s in steps]
        for steps in (before, after)
    )


def flow_view(report: dict, n: int) -> str:
    """How it runs: both sides' steps as lists, and the two pictures under a fold."""
    flow = flows.without_whens(report["flow"])
    before, after = named_jobs(_flow_steps(flow, "before"), _flow_steps(flow, "after"))
    lanes = flows.lane_order(before, after)
    old, new = flows.marks(before, after)
    trigger = str(flow.get("trigger") or "")
    spoken = flows.BACKTICKED.sub(r"\1", trigger)
    columns, pictures = [], []
    for key, title, steps, marks, empty, others, word in (
        ("before", "Before", before, old, "None of these steps ran before", after, "to"),
        (
            "after",
            "After this change",
            after,
            new,
            "None of these steps runs after this change",
            before,
            "from",
        ),
    ):
        nothing = fill("flow_empty.html", text=esc(empty))
        side_notes = (report.get("flow_notes") or {}).get(key) or {}
        if len(given := side_notes.get("marks") or []) == len(steps):
            marks = given
        marks, legend = ran_marks(marks, side_notes.get("unchanged") or [])
        notes = legend + flow_missing(side_notes, report.get("repo") or {})
        columns.append(
            fill(
                "flow_column.html",
                title=esc(title),
                body=(flow_list(steps, marks, moved_labels(steps, marks, others, word)) if steps else nothing)
                + notes,
            )
        )
        label = f"{title}: {spoken} The steps are listed above."
        picture = flow_picture(steps, marks, lanes, label) if steps else nothing
        pictures.append(fill("flow_side.html", title=esc(title), body=picture))
    heading = fill("view_title.html", **{"class": "dt", "n": str(n), "text": "How it runs, before and after"})
    return fill(
        "flow.html",
        heading=heading,
        trigger=prose(trigger),
        lists="".join(columns),
        pictures="".join(pictures),
    )


def table_html(sec: dict, repo: dict) -> str:
    """A table section's table."""
    head = "".join(fill("th.html", text=prose(c)) for c in sec["columns"])
    # A phone hides the head row, so each cell carries its column's name.
    names = [esc(str(c).replace("`", "")) for c in sec["columns"]]
    rows = "".join(
        fill(
            "tr.html",
            cells="".join(
                fill("td.html", label=names[n] if n < len(names) else "", text=rich(cell, repo))
                for n, cell in enumerate(row)
            ),
        )
        for row in sec.get("rows") or []
    )
    cls = ""
    if sec.get("table_class"):
        cls = fill("class_attr.html", **{"class": _kind(sec["table_class"], "table_class")})
    return fill("table.html", table_class=cls, head=head, rows=rows)


def section_html(sec: dict, repo: dict) -> str:
    """One section of the start view: a text in the open, a table as a fold.

    A functions section gives only its intro here; its entries are views of their own.
    """
    kind = sec.get("type")
    intro_template = "intro_sub.html"
    if kind == "table":
        body = table_html(sec, repo)
        intro_template = "intro_p.html"
    elif kind == "functions":
        body = ""
        if not sec.get("intro"):
            return ""
    elif kind == "text":
        body = fill("intro_p.html", text=rich(sec.get("text"), repo))
    else:
        raise ReportError(f"unknown section type {kind!r}")
    intro = fill(intro_template, text=rich(sec["intro"], repo)) if sec.get("intro") else ""
    heading = prose(_heading(sec))
    if kind == "table":
        open_ = " open" if sec.get("open") else ""
        return fill("section_fold.html", open=open_, heading=heading, intro=intro, body=body)
    return fill("section.html", heading=heading, intro=intro, body=body)


def _heading(sec: dict) -> object:
    """A section's heading; older reports call the entries functions, which not all of them are."""
    heading = sec.get("heading")
    if sec.get("type") == "functions" and heading == "Changed functions":
        return "Changed code"
    return heading


# ---------------------------------------------------------------- views and the panel that names them


@dataclass
class View:
    """One thing the right side shows at a time, and its link on the left."""

    anchor: str
    title: str
    kind: str
    body: str
    tag: str = ""


def file_labels(names: list[str]) -> dict[str, str]:
    """The short form of each file name: its last part, or more of them when two files share it."""
    labels = {}
    for name in names:
        parts = name.split("/") if " " not in name else [name]
        for keep in range(1, len(parts) + 1):
            tail = parts[-keep:]
            if sum(other.split("/")[-keep:] == tail for other in names) == 1:
                break
        labels[name] = "/".join(tail)
    return labels


def span_html(run: dict) -> str:
    """What the page says of its range: where it counts from, what is not in it, and the renamed files."""
    said = [run[k] for k in ("counted", "uncommitted_said", "none_explained") if run.get(k)]
    out = "".join(fill("note.html", text=esc(text)) for text in said)
    if renamed := run.get("renamed"):
        items = "".join(
            fill(
                "renamed_item.html",
                to=esc(r["to"]),
                said=esc(say("renamed_changed" if r["changed"] else "renamed_same")),
                **{"from": esc(r["from"])},
            )
            for r in renamed[:UNNAMED_WRITTEN]
        )
        if (more := len(renamed) - UNNAMED_WRITTEN) > 0:
            items += fill("unnamed_more.html", count=esc(f"{more:,}"))
        out += fill("renamed.html", count=esc(_plural(len(renamed), "renamed file")), items=items)
    return out


def start_view(
    report: dict, repo: dict, *, gold: str, doors: str, coverage: str, others: bool, said: str = ""
) -> View:
    """Start here: what to look at, what is not explained, notes and the text and table sections."""
    note = fill("note.html", text=rich(report.get("note"), repo)) if report.get("note") else ""
    left_out = report.get("flow") is None and report.get("flow_omitted") is True
    rest = "".join(
        (
            coverage,
            note,
            fill("flow_omitted.html") if left_out else "",
            "".join(section_html(s, repo) for s in report.get("sections") or []),
            "".join(panel_html(p, repo) for p in report.get("rail") or []),
        )
    )
    if not (gold or rest) and others:
        rest = fill(
            "note.html",
            text="Choose an entry from the list, or use Next to go through them in order.",
        )
    heading = fill("view_title.html", **{"class": "sr", "n": "1", "text": "Start here"})
    return View("start", "Start here", "start", heading + said + gold + doors + rest)


def rule_views(report: dict, repo: dict, start: int) -> tuple[list[View], list]:
    """The entry views, source files first, and (file, entries shown, entries folded) for the panel.

    Each file's first view also holds the anchor older pages gave that file.
    """
    if not any(s.get("type") == "functions" for s in report.get("sections") or []):
        return [], []
    views: list[View] = []
    files = []
    areas = ordered_areas(report.get("rules") or [])
    anchors = area_ids([name for name, _ in areas])
    taken = {*RESERVED_IDS, *anchors.values()}
    large = len(report.get("rules") or []) > FOLD_ABOVE

    def closed(rule: dict) -> bool:
        return folded(rule) or bool(large and minor_kind(rule))

    for area, rules in areas:
        groups = [r for r in rules if not closed(r)], [r for r in rules if closed(r)]
        built = []
        for group in groups:
            mine = []
            for rule in group:
                if rule["id"] in taken:
                    raise ReportError(f"rule id {rule['id']!r} is a name the page uses")
                n = start + len(views)
                test = is_test_area(area) or is_test_area(rule_file(rule))
                body = entry_html(rule, repo, n, test)
                if rule is (*groups[0], *groups[1])[0]:
                    body = fill("anchor.html", id=esc(anchors[area])) + body
                view = View(
                    rule["id"],
                    shown_names(rule)[0],
                    "entry",
                    body,
                    entry_tag(rule),
                )
                views.append(view)
                mine.append((n, view))
            built.append(mine)
        files.append((area, area_count(rules), fold_label(groups[1]) if groups[1] else None, *built))
    return views, files


def toc_link(n: int, view: View, template: str = "toc_link.html") -> str:
    """A view's numbered link."""
    return fill(
        template,
        n=str(n),
        id=esc(quote(view.anchor, safe="")),
        title=prose(view.title),
        tag=view.tag,
    )


def panel_nav(
    views: list[View], files: list, label: object, back: tuple[str, str] | None, doors: bool = False
) -> str:
    """The left panel: the views in reading order, grouped by file, and a link that shows them all."""
    items = []
    if back:
        items.append(fill("toc_extra.html", **{"class": "back", "href": esc(back[0]), "text": esc(back[1])}))
    items += [toc_link(n, view) for n, view in enumerate(views, 1) if view.kind != "entry"]
    if doors:
        text = "What this change opens or closes"
        items.append(fill("toc_extra.html", **{"class": "opens", "href": "#doors", "text": text}))
    names = file_labels([area for area, *_ in files])
    for area, meta, fold, shown, quiet in files:
        short = names[area]
        hidden = area[: len(area) - len(short)]
        items.append(fill("toc_file.html", name=sr(hidden) + esc(short), meta=esc(meta)))
        items += [toc_link(n, view) for n, view in shown]
        if quiet:
            items.append(
                fill(
                    "toc_fold.html",
                    name=esc(fold[0]),
                    meta=esc(fold[1]),
                    items="".join(toc_link(n, view) for n, view in quiet),
                )
            )
            # A link cannot stay in view from inside a closed fold, so the open one has a second place.
            items += [toc_link(n, view, "toc_pin.html") for n, view in quiet]
    items.append(
        fill("toc_extra.html", **{"class": "all", "href": "#all", "text": "Show everything on one page"})
    )
    here = "".join(
        fill("toc_here.html", n=str(n), title=prose(view.title)).rstrip("\n")
        for n, view in enumerate(views, 1)
    )
    return fill("panel_nav.html", label=esc(label), here=here, items="".join(items))


def views_html(views: list[View]) -> str:
    """Each view with its links back and on."""
    out = []
    for n, view in enumerate(views, 1):
        back = fill("pn_start.html")
        if n > 1:
            last = views[n - 2]
            back = fill("pn_back.html", id=esc(quote(last.anchor, safe="")), title=prose(last.title))
        nxt = fill("pn_end.html")
        if n < len(views):
            after = views[n]
            nxt = fill("pn_next.html", id=esc(quote(after.anchor, safe="")), title=prose(after.title))
        out.append(
            fill(
                "view.html",
                **{"class": view.kind},
                n=str(n),
                id=esc(view.anchor),
                body=view.body,
                back=back,
                next=nxt,
            )
        )
    return "".join(out)


def current_css(count: int) -> str:
    """The rules that mark the open view's link. They hold numbers only, never text from the report."""

    def select(tail: str) -> str:
        return ",\n".join(
            fill("current_at.html", n=str(n)) + tail.replace("#", str(n)) for n in range(1, count + 1)
        )

    return fill(
        "current.css",
        pin=select(".pin.n#"),
        keep=select(".n#"),
        link=select(".n#>a"),
        said=select(".n#>a::after"),
        here=select(".h#"),
    )


# ---------------------------------------------------------------- rail


def rail_block(block: dict, repo: dict) -> str:
    """One block of a side panel."""
    ((kind, value),) = block.items()
    if kind == "p":
        return fill("panel_p.html", content=rich(value, repo))
    if kind == "facts":
        items = "".join(fill("fact.html", label=prose(k), text=rich(v, repo)) for k, v in value)
        return fill("facts.html", items=items)
    raise ReportError(f"unknown rail block {kind!r}")


def panel_html(panel: dict, repo: dict) -> str:
    """One side panel."""
    return fill(
        "panel.html",
        heading=prose(panel["heading"]),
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
    said = "Explainer use: " + (", ".join(parts) or "unmeasured")
    return said + (f" (explainer, {use['turns']} turns)" if use.get("turns", 1) > 1 else "")


def version_text(run: dict) -> str:
    """The footer line that names the version that saved the report, and the one drawing it if another."""
    made = run.get("version")
    if not made:
        return say("foot_no_version")
    if made == __version__:
        return say("foot_version", version=made)
    return say("foot_drawn", version=made, drawn=__version__)


def folders_text(compared: dict) -> str:
    """The footer line of a folder comparison: how many files were read and left out."""
    read, left = compared.get("read") or {}, compared.get("left_out") or {}
    return say(
        "foot_folders",
        before=read.get("before"),
        after=read.get("after"),
        before_name=compared.get("before"),
        after_name=compared.get("after"),
        links=left.get("links"),
        others=left.get("other"),
        control=left.get("control_folders"),
    )


_UNNAMED = {
    "changed": "changed; no entry describes it",
    "added": "new; no entry describes it",
    "removed": "removed, shown as it was before; no entry describes it",
}


def unnamed_item(item: dict, repo: dict) -> str:
    """One changed place no entry names, with its lines."""
    name = item.get("name")
    cites = [cite({**c, "function": name or None}, repo) for c in item["at"][:RANGES_WRITTEN]]
    at = ", ".join(cites)
    if more := len(item["at"]) - len(cites):
        at += esc(f" and {more:,} more")
    return fill("unnamed_item.html", at=at, reason=esc(_UNNAMED[item["change"]]))


def coverage_html(skipped: list[dict], unnamed: list[dict] | None = None, repo: dict | None = None) -> str:
    """What the report does not explain: a visible heading with its count, then the list."""
    unnamed = unnamed or []
    if not (skipped or unnamed):
        return ""
    files = len({item["file"] for item in skipped})
    count = " and ".join(
        _plural(n, word) for n, word in ((files, "file"), (len(unnamed), "changed place")) if n
    )
    items = "".join(
        fill("skipped_item.html", file=esc(item["file"]), reason=esc(item["reason"])) for item in skipped
    ) + "".join(unnamed_item(item, repo or {}) for item in unnamed[:UNNAMED_WRITTEN])
    if (more := len(unnamed) - UNNAMED_WRITTEN) > 0:
        items += fill("unnamed_more.html", count=esc(f"{more:,}"))
    template = "skipped.html" if len(skipped) + len(unnamed) <= SKIPPED_SHOWN else "skipped_fold.html"
    return fill(template, count=esc(count), items=items)


def summary_size(summary: object) -> str:
    """A class suffix that sets a long summary in a smaller size; the text is never cut."""
    length = len(str(summary or ""))
    return " xlong" if length > 220 else " long" if length > 90 else ""


def render_one(
    report: dict, *, show_skipped: bool = True, first: list[tuple[bool, str, str, str]] | None = None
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
    # The bar above already names the tool, so the line starts at the project.
    left = str(page.get("tbar_left") or report.get("project") or "").removeprefix("code-manifest · ")
    kicker = " · ".join(x for x in (left, tbar_right(report)) if x)
    summary = report.get("summary")
    hero = fill(
        "hero.html", kicker=esc(kicker), size=summary_size(summary), summary=prose(summary), counts=counts
    )
    flow = report.get("flow")
    rules, files = rule_views(report, repo, 2 if flow is None else 3)
    flowing = [] if flow is None else [View("flow", "How it runs", "flow", flow_view(report, 2))]
    skipped = ((report.get("run") or {}).get("skipped") or []) if show_skipped else []
    # Only a row with no kind is of a file whose content was not read; one file may have two rows.
    unread = len({item["file"] for item in skipped if "kind" not in item})
    doors = doors_html(report.get("doors"), repo, unread)
    start = start_view(
        report,
        repo,
        gold=gold_html(
            look_first(report.get("rules") or [], repo, report.get("summary")) if first is None else first,
            notice(report.get("sections") or []),
        ),
        doors=doors,
        coverage=coverage_html(skipped, report.get("unnamed") if show_skipped else None, repo),
        others=bool(flowing or rules),
        said=span_html(report.get("run") or {}) if show_skipped else "",
    )
    views = [start, *flowing, *rules]
    css = _template("styles.css") + (_template("flow.css") if flow is not None else "")
    css += _template("doors.css") if doors else ""
    css += current_css(len(views))
    lines = [rich(x, repo) for x in report.get("footer") or []]
    lines.append(esc(usage_text(report.get("run") or {})))
    if copied := (report.get("run") or {}).get("copied"):
        lines.append(esc(say("foot_copied", same=copied.get("same"), of=copied.get("of"))))
    if compared := (report.get("run") or {}).get("folders"):
        lines.append(esc(folders_text(compared)))
    lines.append(esc(version_text(report.get("run") or {})))
    foot = fill("foot.html", lines="".join(fill("foot_line.html", text=x) for x in lines))
    link = page.get("header_link")
    header_link, back = "", None
    if link and safe_href(link.get("href")):
        header_link = fill("header_link.html", href=esc(link["href"]), text=esc(link.get("text")))
        back = (link["href"], str(link.get("text") or ""))
    functions = [s for s in report.get("sections") or [] if s.get("type") == "functions"]
    description = page.get("description")
    page_html = fill(
        "page.html",
        title=esc(page.get("title") or f"Code manifest: {report.get('project', '')}"),
        meta_description=fill("meta_description.html", content=esc(description)) if description else "",
        css=css,
        word=esc(page.get("word") or "report"),
        header_link=header_link,
        aria_label=esc(page.get("aria_label") or "What this change does"),
        hero=hero,
        panel=panel_nav(
            views, files, (_heading(functions[0]) if functions else None) or "Report", back, bool(doors)
        ),
        views=views_html(views),
        foot=foot,
    )
    try:
        page_html.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ReportError(f"report text is not valid Unicode ({exc.reason})") from exc
    return page_html


def page_name(files: list[str]) -> dict[str, str]:
    """A page file name per source file for a split report, unique after slugging."""
    names: dict[str, str] = {}
    stem = INDEX_PAGE.removesuffix(".html")
    for f in files:
        base = stem + "-" + (slug(f)[:68].strip("-") or "changes")  # the whole name stays under 100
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
        "doors": None,
        "flow_omitted": False,
        "unnamed": [],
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
            "renamed" if "renamed" in r else r.get("status_label") or r["status"],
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
    """Every page of a report by file name: INDEX_PAGE alone, or an index plus a page per file above SPLIT_ABOVE."""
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
    pages = {
        INDEX_PAGE: render_one(
            index, first=look_first(rules, report.get("repo") or {}, report.get("summary"), names)
        )
    }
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
        print("usage: render report.json out.html", file=sys.stderr)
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
        try:
            target = out if name == INDEX_PAGE else out.parent / name
            outfile.write(target, page, below=None, ours=outfile.page)
        except OSError as exc:
            print(f"report error: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
