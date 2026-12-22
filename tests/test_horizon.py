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
MODE_WORDS = json.loads(
    (ROOT / "plugins/code-manifest/code_manifest/data/mode_words.json").read_text(encoding="utf-8")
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
            if key == "mode":
                # A mode is printed in plain words; "none" has none.
                if words := MODE_WORDS.get(value, value):
                    yield where, "text", words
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
    """The text of each fact line of the panel."""
    return [" ".join(li.get_text().split()) for li in panel.select(".gfacts li")]


def names(panel) -> list[str]:
    """The headline of each panel entry."""
    return [a.get_text() for a in panel.select("a.gname")]


def outcome(operation, target):
    """An outcome with a citation."""
    return {"operation": operation, "target": target, "citation": CITE}


def condition(text):
    """A decision with a citation."""
    return {"mode": "none", "condition": text, "citation": CITE}


def test_the_panel_has_one_entry_per_function_with_its_lines_under_it():
    """The sample's removed function and new file write are listed, each citing file and lines only."""
    panel = gold_of(load())
    assert panel.h2.get_text() == "Look at this first"
    assert names(panel) == ["legacy_total", "log_refund"]
    assert lines(panel) == [
        "Function removed. at billing/amounts.py:70-71",
        "New: append one line to refunds.log at billing/audit.py:12-13",
    ]
    link = panel.select("a.gname")[1]
    assert link["href"] == "#log-refund"
    assert panel.select("a.cite")[1]["href"].endswith("billing/audit.py#L12-L13")


def test_the_panel_names_a_function_by_its_title_with_the_code_name_under_it():
    """The plain title leads; the code name follows without the file path or the opening brace."""
    report = minimal()
    report["rules"][0].update(
        title="Accept orders with a hold id",
        entry_point="func orders(w Writer) { (go/orders.go)",
        outcomes=[outcome("write", "a"), outcome("write", "b")],
    )
    panel = gold_of(report)
    assert names(panel) == ["Accept orders with a hold id"]
    assert panel.select_one(".ccode").get_text() == "func orders(w Writer)"
    assert [line.split(" at ")[0] for line in lines(panel)] == ["New: write a", "New: write b"]


def test_the_panel_lists_a_condition_that_is_no_longer_quoted():
    """A condition of the before block that is not quoted now is listed; one that stayed is not."""
    report = minimal()
    report["rules"][0]["before"] = {"decisions": [condition("a  > 0"), condition("user.is_admin")]}
    report["rules"][0]["decisions"] = [condition("a > 0")]
    assert lines(gold_of(report)) == ["This line is no longer in the file: user.is_admin at m.py:3-4"]


@pytest.mark.parametrize(
    ("count", "line"),
    [
        (0, "Function removed."),
        (1, "Function removed. It had 1 condition."),
        (4, "Function removed. It had 4 conditions."),
    ],
)
def test_a_removed_function_is_one_line(count, line):
    """A removed function gives one line with its number of conditions; each stays in its fold."""
    report = minimal()
    report["rules"][0].update(
        status="missing", before={"decisions": [condition(f"c{n}") for n in range(count)]}
    )
    soup = BeautifulSoup(render(report), "html.parser")
    assert [li.split(" at ")[0] for li in lines(soup.select_one(".gold"))] == [line]
    assert [c.get_text() for c in soup.select("section.entry .rows code")] == [f"c{n}" for n in range(count)]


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


def writer(n, file="a.py"):
    """A function whose one outcome is a write."""
    return {**rule(n, file=file), "outcomes": [outcome("write", f"f{n}")]}


def test_the_panel_shows_three_functions_and_folds_the_rest():
    """Three source functions are in the open; other sources and every test file are under more."""
    rules = [writer(0, "tests/test_a.py"), *(writer(n) for n in range(1, 6))]
    panel = gold_of(report_of(*rules))
    assert GOLD_SHOWN == 3
    assert [a.get_text() for a in panel.find("ul", recursive=False).select("a.gname")] == [
        "fn1",
        "fn2",
        "fn3",
    ]
    assert panel.select_one("details summary").get_text() == "3 more"
    assert [a.get_text() for a in panel.select("details a.gname")] == ["fn4", "fn5", "fn0"]


def test_facts_from_test_files_alone_are_shown_open():
    """With only test files their facts take the open places: the panel is never just a closed fold."""
    panel = gold_of(report_of(writer(1, "tests/test_a.py"), writer(2, "pkg/test/b.py")))
    assert panel.find("ul", recursive=False) is not None
    assert panel.select_one("details") is None
    assert names(panel) == ["fn1", "fn2"]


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
    assert len(panel.select(".gfacts li")) == 2 and not panel.find(["script", "img"])
    assert panel.select_one(".ccode").get_text() == EVIL and panel.code.get_text() == EVIL


def row(report: dict) -> list[str]:
    """The first entry's names: its panel link, its heading and the line under the heading."""
    soup = BeautifulSoup(render(report), "html.parser")
    entry = soup.select_one("section.entry")
    link = soup.select_one(f'.toc a[href="#{entry["id"]}"] .nt')
    return [link.get_text(), entry.h2.get_text(), " ".join(entry.select_one(".where").get_text().split())]


def test_a_closed_row_leads_with_the_title_and_puts_the_code_name_under_it():
    """A plain title leads; the file path and brace are dropped from the name under it."""
    report = minimal()
    entry = "func orders(w Writer) { (go/orders.go)"
    report["rules"][0].update(title="Accept orders with a hold id", entry_point=entry)
    title = "Accept orders with a hold id"
    assert row(report) == [title, title, "func orders(w Writer) in go/orders.go"]
    inside = BeautifulSoup(render(report), "html.parser").select_one("section.entry")
    assert inside.select_one(".rentry").get_text() == entry
    assert inside.select_one(".pane p").get_text() == "does a thing"


def test_a_title_that_is_only_the_name_gets_the_first_sentence():
    """When the title says no more than the name, the explanation leads the entry with its first sentence."""
    assert row(load()) == ["refund_amount", "refund_amount", "refund_amount in billing/amounts.py"]
    soup = BeautifulSoup(render(load()), "html.parser")
    assert soup.select_one("section.entry .pane.is p").get_text().startswith("Works out how much to refund.")
    report = minimal()
    report["rules"][0].update(title="add", entry_point="Cart.add (cart.py)")
    assert row(report) == ["add", "add", "Cart.add in cart.py"]


def test_the_line_above_the_headline_names_the_project_once():
    """It holds the project and the range; the tool is named in the bar."""
    report = minimal()
    report["project"] = "code-manifest"
    report["run"] = {"id": "abc..def"}
    assert BeautifulSoup(render(report), "html.parser").select_one(".kicker").get_text() == (
        "code-manifest · abc..def"
    )
    kicker = BeautifulSoup(render(load()), "html.parser").select_one(".kicker")
    assert kicker.get_text() == "ledgerlite · 9c41e2a..f02b7d1"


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
    """The panel names every file, one or many, and each of its links lands on an entry of that file."""
    soup = BeautifulSoup(render(load()), "html.parser")
    assert [h.get_text() for h in soup.select(".toc h2")] == ["billing/amounts.py", "billing/audit.py"]
    assert all(soup.find(id=a["href"][1:]) for a in soup.select(".toc a"))
    assert not soup.find("aside")
    one = BeautifulSoup(render(report_of(rule(1), rule(2))), "html.parser")
    assert [h.get_text() for h in one.select(".toc h2")] == ["a.py"]


def test_files_that_slug_alike_get_their_own_anchor():
    """Two files with the same slug are two anchors, each on that file's first entry."""
    soup = BeautifulSoup(render(report_of(rule(1, file="a/b.py"), rule(2, file="a-b.py"))), "html.parser")
    anchors = [soup.find(id=name).find_parent("section")["id"] for name in ("area-a-b-py", "area-a-b-py-2")]
    assert anchors == ["R-1", "R-2"]


def test_the_page_loads_nothing():
    """No script, outside font, image or stylesheet."""
    html = render(load())
    soup = BeautifulSoup(html, "html.parser")
    assert not soup.find(["script", "img", "link", "iframe", "object"])
    assert "@import" not in html and "url(" not in html
