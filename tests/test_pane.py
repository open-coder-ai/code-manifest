"""Tests for the left panel and the one-entry-at-a-time view: marking, fallbacks, and what is different."""

import re

import pytest
from bs4 import BeautifulSoup
from test_large import big, report_of, rule
from test_render import CITE, EVIL, load, minimal

from code_manifest.render import SPLIT_ABOVE, ReportError, render, render_pages


def soup_of(report: dict) -> BeautifulSoup:
    """The first page of a report, parsed."""
    return BeautifulSoup(render(report), "html.parser")


def style_of(page: str) -> str:
    """The text of the page's one style block."""
    assert page.count("<style>") == 1 and page.count("</style>") == 1
    return page.split("<style>")[1].split("</style>")[0]


def changed(before: dict, **now) -> dict:
    """The minimal report with one function that has a before block."""
    report = minimal()
    report["rules"][0].update(before=before, **now)
    return report


def said(report: dict) -> list[tuple[str, str]]:
    """(chip, text) of each row of the first entry outside the fold of unchanged lines."""
    entry = soup_of(report).select_one("section.entry")
    return [
        (li.select_one(".rk").get_text(), " ".join(li.select_one(".rb").get_text(" ").split()))
        for li in entry.select(".rows li")
        if not li.find_parent("details")
    ]


def quiet(report: dict) -> tuple[str, list[str]]:
    """The fold of the first entry: its label and the conditions or outcomes in it."""
    fold = soup_of(report).select_one("section.entry details.samebox")
    return fold.summary.get_text(), [li.select_one(".rb").get_text(" ") for li in fold.select("li")]


def cond(text, mode="none", effect=None, line=3):
    """A decision with a citation."""
    cite = {**CITE, "start_line": line, "end_line": line}
    return {"mode": mode, "condition": text, "citation": cite, **({"effect": effect} if effect else {})}


def out(operation, target):
    """An outcome with a citation."""
    return {"operation": operation, "target": target, "citation": CITE}


@pytest.mark.parametrize(
    "bad",
    [
        'x"]){}</style><script>alert(1)</script>',
        "a}body{display:none",
        "a:target),.x{",
        "\\3c/style>",
        EVIL,
    ],
)
def test_a_hostile_id_never_reaches_the_style_block(bad):
    """The marking rules hold numbers only, so an id cannot add a rule or close the block."""
    report = report_of(rule(1), rule(2, behaviour="unchanged"))
    plain = style_of(render(report))
    report["rules"][0]["id"], report["rules"][1]["id"] = bad, bad + "2"
    page = render(report)
    assert style_of(page) == plain
    soup = BeautifulSoup(page, "html.parser")
    assert not soup.find("script") and [s["id"] for s in soup.select("section.entry")] == [bad, bad + "2"]


def test_no_report_text_is_in_the_style_block():
    """Two reports of the same shape have the same styles."""
    one = report_of(rule(1, file="secretname.py", text="secretword"))
    assert style_of(render(one)) == style_of(render(report_of(rule(2))))


@pytest.mark.parametrize("bad", ["all", "start", "flow", "summary", "area-a-py"])
def test_a_rule_cannot_take_an_id_the_page_uses(bad):
    """A rule id that would name two places is refused."""
    report = report_of(rule(1))
    report["rules"][0]["id"] = bad
    with pytest.raises(ReportError):
        render(report)


def test_every_rule_that_hides_a_view_or_marks_a_link_needs_has():
    """A browser without :has() drops those rules whole, so it shows every view."""
    css = re.sub(r"@media print\{.*", "", style_of(render(load())), flags=re.DOTALL)
    hiding = [
        selector
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
        if ".view" in selector and "display:none" in body
    ]
    assert hiding and all(":has(" in selector for selector in hiding)


def test_each_view_is_named_by_a_heading_and_can_take_focus():
    """Following a link moves focus to the view, which its heading names."""
    soup = soup_of(load())
    views = soup.select("section.view")
    assert [v["tabindex"] for v in views] == ["-1"] * len(views)
    assert [soup.find(id=v["aria-labelledby"]).name for v in views] == ["h2"] * len(views)


def test_back_and_next_walk_every_view_in_the_order_of_the_panel():
    """The panel's links, the views and the Next links agree."""
    soup = soup_of(load())
    order = [v["id"] for v in soup.select("section.view")]
    assert [a["href"][1:] for a in soup.select(".toc li[class^=n] a")] == order
    assert [a["href"][1:] for a in soup.select(".pn a.nx")] == order[1:]
    assert [a["href"][1:] for a in soup.select(".pn a.pv")] == order[:-1]
    assert soup.select_one(".toc .all a")["href"] == "#all" and soup.find(id="all")


def test_a_split_page_lists_its_own_entries_and_the_way_back():
    """A file page's panel links only that page; the index panel names no function of another page."""
    pages = render_pages(big(SPLIT_ABOVE + 1))
    for name, page in pages.items():
        soup = BeautifulSoup(page, "html.parser")
        inside = [a["href"] for a in soup.select(".toc a") if a["href"].startswith("#")]
        assert all(soup.find(id=href[1:]) for href in inside), name
        assert bool(soup.select(".toc .back")) is (name != "code-manifest-report.html")


def test_a_repeated_condition_is_matched_one_for_one():
    """Two of the same text before and one now is one Same and one Gone, not two Same."""
    report = changed({"decisions": [cond("ok", line=1), cond("ok", line=2)]}, decisions=[cond("ok")])
    assert said(report) == [("Gone", "ok")]
    assert quiet(report) == ("1 listed the same before and now", ["ok"])
    report = changed({"decisions": [cond("ok")]}, decisions=[cond("ok"), cond("ok")])
    assert said(report) == [("New", "ok")]


def test_a_condition_reworded_is_the_same_code_and_keeps_both_sentences():
    """The fold says so in its label and shows what each side said, with each side's lines."""
    report = changed(
        {"decisions": [cond("n > 0", effect="adds it", line=1)]},
        decisions=[cond("n  >  0", effect="subtracts it", line=2)],
    )
    assert said(report) == []
    label, rows = quiet(report)
    assert label == "1 with the same code before and now (1 described differently)"
    assert " ".join(rows[0].split()) == "n > 0 Before: adds it Now: subtracts it"
    fold = soup_of(report).select_one("section.entry details.samebox")
    assert [c.get_text() for c in fold.select(".cite")] == ["m.py:1 · f", "m.py:2 · f"]


def test_a_condition_whose_mode_differs_is_changed():
    """The same text that now stops with an error is not listed as the same."""
    report = changed({"decisions": [cond("ok", "open")]}, decisions=[cond("ok", "closed")])
    assert said(report) == [
        ("Changed", "Was: ok carries on when the check fails Now: ok stops with an error")
    ]
    assert not soup_of(report).select("section.entry details.samebox")


def test_one_gone_and_one_new_outcome_of_an_operation_make_one_changed_row():
    """Two of an operation on a side stay apart, since which became which is not listed."""
    one = changed({"outcomes": [out("write", "a")]}, outcomes=[out("write", "b")])
    assert said(one) == [("Changed", "Was: write a Now: write b")]
    two = changed({"outcomes": [out("write", "a"), out("write", "c")]}, outcomes=[out("write", "b")])
    assert said(two) == [("Gone", "write a"), ("Gone", "write c"), ("New", "write b")]


def test_no_difference_is_said_about_the_listed_lines_only():
    """With nothing different the entry claims only that about what is listed."""
    report = changed({"outcomes": [out("return", "x")]}, outcomes=[out("return", "x")])
    text = soup_of(report).select_one("section.entry").get_text(" ")
    assert "No listed condition or outcome differs." in text and "unchanged" not in text.lower()


def test_a_before_block_with_nothing_listed_marks_nothing_as_new_against_it():
    """Only words about before: the current lines are shown as they are."""
    report = changed({"explanation": {"text": "was"}}, outcomes=[out("write", "log")])
    assert said(report) == [("Does", "write log")]
    assert "What is different" not in soup_of(report).get_text()


def test_the_panel_says_new_only_when_the_old_side_has_no_such_operation():
    """A write to somewhere else is a changed write; a first write is new."""
    report = changed({"outcomes": [out("write", "a")]}, outcomes=[out("write", "b"), out("POST", "h")])
    lines = [li.get_text().split(" at ")[0] for li in soup_of(report).select(".gold .gfacts li")]
    assert lines == ["Changed: write b", "New: POST h"]


@pytest.mark.parametrize(
    ("before", "shown"),
    [
        ("Before, it sent one line.", "It sent one line."),
        ("before,  refund_total added it.", "refund_total added it."),
        ("Before the change it sent.", "Before the change it sent."),
    ],
)
def test_the_before_pane_does_not_say_before_twice(before, shown):
    """A leading "Before," goes; a name from the code keeps its small letter."""
    report = changed({"explanation": {"text": before}})
    assert soup_of(report).select_one(".pane.was p").get_text() == shown


def test_a_citation_draws_the_file_name_and_holds_the_rest_of_the_path():
    """The text of a citation is the whole of it; the folders and the entry's own function are not drawn."""
    report = minimal()
    where = {**CITE, "file": "pkg/deep/m.py", "function": "Cart.add"}
    report["rules"][0].update(
        entry_point="Cart.add (pkg/deep/m.py)", outcomes=[{**out("write", "x"), "citation": where}]
    )
    cite = soup_of(report).select_one("section.entry .cite")
    assert cite.get_text() == "pkg/deep/m.py:3-4 · Cart.add"
    assert [s.get_text() for s in cite.select(".sr")] == ["pkg/deep/", " · Cart.add"]


def test_files_that_share_a_name_keep_enough_of_the_path():
    """The panel draws the shortest ending that tells two files apart, and holds the rest."""
    soup = soup_of(report_of(rule(1, file="x/a/m.py"), rule(2, file="x/b/m.py"), rule(3, file="x/n.py")))
    drawn = []
    for heading in soup.select(".toc h2"):
        full = heading.get_text()
        hidden = "".join(s.get_text() for s in heading.select(".sr"))
        drawn.append((full, full.removeprefix(hidden)))
    assert drawn == [("x/a/m.py", "a/m.py"), ("x/b/m.py", "b/m.py"), ("x/n.py", "n.py")]


def test_an_entry_point_with_no_file_is_named_once():
    """With nothing to say about where, the line under the heading is the name alone."""
    report = minimal()
    report["rules"][0]["entry_point"] = "startup"
    assert soup_of(report).select_one("section.entry .where").get_text() == "startup"


def test_the_copied_count_shows_under_every_view_and_never_in_a_fold():
    """The line from save stays in the open below the views, Start here among them."""
    report = minimal()
    report["run"] = {"id": "r", "copied": {"same": 2, "of": 5}}
    for page in render_pages(report).values():
        soup = BeautifulSoup(page, "html.parser")
        line = next(d for d in soup.select(".foot div") if d.get_text().startswith("2 of 5 texts"))
        assert not line.find_parent(["details", "section"])
