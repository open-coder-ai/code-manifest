"""Tests for the answer-card page: nothing in the report is lost, and the top panel holds facts only."""

import copy
import json
import re

import pytest
from bs4 import BeautifulSoup
from test_large import big, report_of, rule
from test_render import CITE, EVIL, ROOT, load, minimal

from code_manifest.render import (
    GOLD_SHOWN,
    SKIPPED_SHOWN,
    SPLIT_ABOVE,
    STATUS,
    cite_text,
    cite_url,
    first_sentence,
    render,
    render_pages,
)

FIXTURES = sorted(
    [
        *(ROOT / "tests" / "fixtures").rglob("*report.json"),
        *(ROOT / "eval" / "sleeper" / "results").rglob("report.json"),
    ]
)
# Keys whose values steer the page and are not page text.
NOT_TEXT = {"schema_version", "kind", "type", "table_class", "behaviour", "base", "head", "url_template"}
NOT_TEXT_PATHS = {"project", "page", "run.id", "rules.status", "sections.heading"}
# The before block prints under its own "Before:" label, so its explanation label was never page text.
NOT_TEXT_PATHS |= {"rules.before.explanation.label"}


def squash(value: object) -> str:
    """A text without whitespace or case, so a fact matches however the markup splits it."""
    return re.sub(r"\s+", "", str(value)).casefold()


def facts(node, path=""):
    """(path, "text" or "cite", value) for every fact of a report, whatever the field is called."""
    if isinstance(node, list):
        for item in node:
            yield from facts(item, path)
    elif isinstance(node, dict):
        if "file" in node and "start_line" in node:
            yield path, "cite", node
            return
        for key, value in node.items():
            where = f"{path}.{key}" if path else key
            if key in NOT_TEXT or where in NOT_TEXT_PATHS or where.startswith("page."):
                continue
            if key == "mode" and value == "none":
                continue
            yield from facts(value, where)
    elif isinstance(node, (str, int, float)) and str(node).strip():
        yield path, "text", node


def missing_from(report: dict, pages: dict[str, str]) -> list[str]:
    """The facts of a report that no page shows, open or folded."""
    soups = [BeautifulSoup(page, "html.parser") for page in pages.values()]
    text = squash(" ".join(s.main.get_text(" ") for s in soups))
    links = {a["href"] for s in soups for a in s.find_all("a", href=True)}
    lost = []
    repo = report.get("repo") or {}
    for path, kind, value in facts(report):
        if kind == "cite":
            url = cite_url(value, repo)
            if squash(cite_text(value)) not in text or (url and url not in links):
                lost.append(f"{path}: {cite_text(value)}")
        elif not path.startswith("run.usage") and squash(value) not in text:
            lost.append(f"{path}: {value}")
    for item in report.get("rules") or []:
        word = item.get("status_label") or STATUS[item["status"]][1]
        if squash(word) not in text:
            lost.append(f"status {word}")
    return lost


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_every_fact_of_every_fixture_is_on_the_page(path):
    """Each fact, citation, outcome, skip and note of a fixture shows, with its skips in the open."""
    report = json.loads(path.read_text(encoding="utf-8"))
    report.setdefault("sections", [{"type": "functions", "heading": "Changed code"}])
    assert not missing_from(report, render_pages(report))
    report["note"] = "A note for this run."
    report["run"] = {"id": "r", "skipped": [{"file": "a.lock", "reason": "matches *.lock"}]}
    pages = render_pages(report)
    assert not missing_from(report, pages)
    gap = BeautifulSoup(pages["report.html"], "html.parser").select_one(".gap h2")
    assert gap.get_text() == "Not explained (1 file)" and not gap.find_parent("details")


def test_nothing_is_lost_when_a_report_is_split():
    """The facts of a large report show across its index and file pages."""
    report = big(SPLIT_ABOVE + 1)
    for n, item in enumerate(report["rules"]):
        item["outcomes"] = [{"operation": "write", "target": f"file-{n}.log", "citation": CITE}]
    assert not missing_from(report, render_pages(report))


def test_the_check_above_notices_a_lost_fact():
    """The helper is not vacuous: a page from a report without a fact reports it as lost."""
    report = load()
    less = copy.deepcopy(report)
    less["rules"][0]["example"]["text"] = "Other."
    assert any("rules.example.text" in line for line in missing_from(report, render_pages(less)))


def test_many_skips_keep_a_visible_line_and_fold_only_the_list():
    """Above the shown limit the count stays in the open and the file names fold."""
    report = minimal()
    skipped = [{"file": f"v/{n}.js", "reason": "vendored"} for n in range(SKIPPED_SHOWN + 1)]
    report["run"] = {"id": "r", "skipped": skipped}
    gap = BeautifulSoup(render(report), "html.parser").select_one(".gap")
    assert gap.h2.get_text() == f"Not explained ({len(skipped)} files)" and not gap.h2.find_parent("details")
    assert [c.get_text() for c in gap.select("details code")] == [s["file"] for s in skipped]


def gold_of(report: dict):
    """The top panel of a report's first page, or None."""
    return BeautifulSoup(render(report), "html.parser").select_one(".gold")


def lines(panel) -> list[str]:
    """The text of each panel item."""
    return [" ".join(li.get_text(" ").split()) for li in panel.select("li")]


def outcome(operation, target):
    """An outcome with a citation."""
    return {"operation": operation, "target": target, "citation": CITE}


def test_the_panel_repeats_reaching_outcomes_and_links_their_lines():
    """The sample's one file write is listed with its function and its source lines."""
    panel = gold_of(load())
    assert panel.h2.get_text() == "Look at this first"
    assert lines(panel) == [
        "log_refund (billing/audit.py) now: append one line to refunds.log at billing/audit.py:12-13 · log_refund"
    ]
    assert panel.select_one("a.gname")["href"] == "#log-refund"
    assert panel.select_one("a.cite")["href"].endswith("billing/audit.py#L12-L13")


def test_the_panel_lists_a_condition_that_is_no_longer_quoted():
    """A condition of the before block that is not quoted now is listed; one that stayed is not."""
    report = minimal()
    keep = {"mode": "none", "condition": "a  > 0", "citation": CITE}
    gone = {"mode": "none", "condition": "user.is_admin", "citation": {**CITE, "commit": "def5678"}}
    report["rules"][0]["before"] = {"decisions": [keep, gone]}
    report["rules"][0]["decisions"] = [{**keep, "condition": "a > 0"}]
    assert lines(gold_of(report)) == [
        "f (m.py) condition before, not quoted now: when user.is_admin at m.py:3-4 · f"
    ]


@pytest.mark.parametrize(
    "change",
    [
        {},
        {"outcomes": [outcome("return", "x")]},
        {"outcomes": [outcome("write", "log")], "before": {"outcomes": [outcome("Write", "LOG")]}},
        {"outcomes": [outcome("write", "log")], "behaviour": "unchanged"},
    ],
)
def test_without_such_a_fact_there_is_no_panel_and_no_clean_claim(change):
    """A plain return, an outcome that did not change and a folded function make no panel."""
    report = minimal()
    report["rules"][0].update(change)
    html = render(report)
    assert gold_of(report) is None
    for claim in ("Look at this first", "Nothing new", "No risk", "safe to", "clean"):
        assert claim not in BeautifulSoup(html, "html.parser").main.get_text(), claim


def test_the_panel_shows_a_few_items_and_folds_the_rest():
    """Every item stays; only the first ones are in the open."""
    report = minimal()
    report["rules"][0]["outcomes"] = [outcome("write", f"f{n}") for n in range(GOLD_SHOWN + 3)]
    panel = gold_of(report)
    assert len(panel.find("ul", recursive=False).find_all("li")) == GOLD_SHOWN
    assert panel.select_one("details summary").get_text() == "3 more"
    assert len(panel.select("li")) == GOLD_SHOWN + 3


def test_a_split_index_links_panel_items_to_the_file_pages():
    """On the index of a large report each item points at the function on its file page."""
    report = big(SPLIT_ABOVE + 1)
    report["rules"][5]["outcomes"] = [outcome("POST", "https://h.example/")]
    pages = render_pages(report)
    href = BeautifulSoup(pages["report.html"], "html.parser").select_one(".gold a.gname")["href"]
    name, _, anchor = href.partition("#")
    assert BeautifulSoup(pages[name], "html.parser").find(id=anchor)


def test_panel_text_is_escaped():
    """Hostile names, targets and conditions stay text in the panel."""
    report = minimal()
    report["rules"][0].update(
        entry_point=EVIL,
        outcomes=[outcome("write", EVIL)],
        before={"decisions": [{"mode": "none", "condition": EVIL, "citation": CITE}]},
    )
    panel = gold_of(report)
    assert len(panel.select("li")) == 2 and not panel.find(["script", "img"])
    assert panel.select_one("a.gname").get_text() == EVIL and panel.code.get_text() == EVIL


def test_a_closed_row_shows_name_status_and_first_sentence():
    """Each function is a closed fold whose row carries its status, name and first sentence."""
    cap = BeautifulSoup(render(load()), "html.parser").select_one("details.cap")
    assert not cap.has_attr("open")
    assert [c.get_text() for c in cap.summary.find_all(recursive=False)] == [
        "Changed",
        "refund_amount (billing/amounts.py)",
        "Works out how much to refund.",
    ]


@pytest.mark.parametrize(
    ("text", "first"),
    [
        ("Sends it. Then stops.", "Sends it. Then stops."),
        ("It now sends the order. Before, it did not.", "It now sends the order."),
        ("Reads a file, e.g. The log. Then stops.", "Reads a file, e.g. The log."),
        ("Does these steps: 1. Read it. 2. Send it.", "Does these steps: 1. Read it."),
        ("No full stop here", "No full stop here"),
        (None, ""),
    ],
)
def test_first_sentence(text, first):
    """A sentence ends at a stop before a capital, not at a list number or an abbreviation."""
    assert first_sentence(text) == first


@pytest.mark.parametrize(("length", "size"), [(90, None), (91, "long"), (221, "xlong")])
def test_a_long_summary_is_smaller_and_never_cut(length, size):
    """The headline takes a smaller size as it grows and keeps every character."""
    report = minimal()
    report["summary"] = ("word " * 100)[:length]
    head = BeautifulSoup(render(report), "html.parser").h1
    assert head.get_text() == report["summary"]
    assert [c for c in head["class"] if c != "lead"] == ([size] if size else [])


def test_the_counts_sit_under_the_headline():
    """The count line follows the headline inside the header."""
    header = BeautifulSoup(render(load()), "html.parser").header
    assert header.h1.find_next_sibling("p").get_text() == "1 Changed · 1 Added · 1 Removed"


def test_a_list_of_files_replaces_the_side_list_only_for_more_than_one_file():
    """Two files get a list whose links land on their groups; one file gets none; no side list remains."""
    soup = BeautifulSoup(render(load()), "html.parser")
    assert [a.get_text() for a in soup.select(".files a")] == ["billing/amounts.py", "billing/audit.py"]
    assert all(soup.find(id=a["href"][1:]) for a in soup.select(".files a"))
    assert not soup.find("aside")
    assert not BeautifulSoup(render(report_of(rule(1), rule(2))), "html.parser").select(".files")


def test_files_that_slug_alike_get_their_own_anchor():
    """Two files with the same slug are two anchors."""
    soup = BeautifulSoup(render(report_of(rule(1, file="a/b.py"), rule(2, file="a-b.py"))), "html.parser")
    assert [a["href"] for a in soup.select(".files a")] == ["#area-a-b-py", "#area-a-b-py-2"]


def test_the_page_loads_nothing():
    """No script, outside font, image or stylesheet."""
    html = render(load())
    soup = BeautifulSoup(html, "html.parser")
    assert not soup.find(["script", "img", "link", "iframe", "object"])
    assert "@import" not in html and "url(" not in html
