"""The before and after flow: marks, checks, the dropped diagram and the page."""

import copy
import json
import subprocess

import pytest
from bs4 import BeautifulSoup
from flow_cases import CASES, baseline_report, build, flow_of
from test_large import big
from test_render import EVIL, ROOT, load

from code_manifest import flow as flows
from code_manifest.cite import check_flow, flow_notes
from code_manifest.cli import SCHEMA, save
from code_manifest.render import SPLIT_ABOVE, ReportError, render, render_pages
from code_manifest.schema_check import schema_errors

LEFT_OUT = "The diagram was left out because its steps could not be checked."


@pytest.fixture(scope="module")
def sleeper(tmp_path_factory):
    """The sleeper repo and each case's (base, head)."""
    path = tmp_path_factory.mktemp("sleeper") / "repo"
    return str(path), build(path)


def case(sleeper, name):
    """(repo, base, head, flow, rules) of one case."""
    repo, shas = sleeper
    base, head = shas[name]
    return repo, base, head, flow_of(name, base, head), baseline_report(name, base, head)["rules"]


def problems(sleeper, name, change):
    """The problems of a case's flow after change(flow)."""
    repo, base, head, flow, rules = case(sleeper, name)
    change(flow)
    return check_flow(flow, rules, repo, base, head)


def step(source, target, text="do it", **more):
    return {"from": source, "to": target, "text": text, **more}


# ------------------------------------------------------------ marks


def test_marks_changed_new_gone():
    before = [step("a", "b"), step("b", "c", "old"), step("c", "d")]
    after = [step("a", "b"), step("b", "c", "new"), step("b", "Files")]
    assert flows.marks(before, after) == (["", "Changes", "Gone"], ["", "Changed", "New"])


def test_a_new_when_alone_is_a_change():
    assert flows.marks([step("a", "b")], [step("a", "b", when="x is 1")]) == (["Changes"], ["Changed"])


def test_marks_of_a_repeated_pair_do_not_shift():
    """An identical step stays unmarked when the same (from, to) is added before it."""
    before = [step("a", "b", "one"), step("a", "b", "two")]
    after = [step("a", "b", "zero"), step("a", "b", "one"), step("a", "b", "two")]
    assert flows.marks(before, after) == (["", ""], ["New", "", ""])


def test_one_side_empty():
    assert flows.marks([], [step("a", "b")]) == ([], ["New"])
    assert flows.marks([step("a", "b")], []) == (["Gone"], [])


def test_c11_marks(sleeper):
    flow = case(sleeper, "c11")[3]
    old, new = flows.marks(flow["before"], flow["after"])
    assert old == ["", "", "Changes", "Changes", "Changes", "", ""]
    assert new == ["", "", "Changed", "Changed", "Changed", "New", "New", "", ""]


# ------------------------------------------------------------ checks


@pytest.mark.parametrize("name", CASES)
def test_the_hand_written_flows_pass(sleeper, name):
    repo, base, head, flow, rules = case(sleeper, name)
    report = {**baseline_report(name, base, head), "flow": flow}
    assert not schema_errors(report, SCHEMA)
    assert check_flow(flow, rules, repo, base, head) == []


def edit(side, n, **values):
    """A change to one step; a citation value replaces that key of the citation."""

    def change(flow):
        item = flow[side][n]
        for key, value in values.items():
            where = item["citation"] if key in item["citation"] or key == "end_line" else item
            where[key] = value

    return change


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        (edit("after", 0, commit="0" * 40), "must cite the head commit"),
        (edit("before", 0, file="go/gateway/none.go"), "cannot read"),
        (edit("after", 0, start_line=900, end_line=900), "outside"),
        (edit("after", 2, to="sendMail"), "sendMail is not named"),
        (edit("after", 2, to="orders"), "from and to are both orders"),
    ],
)
def test_each_refusal(sleeper, change, expected):
    assert any(expected in p for p in problems(sleeper, "c11", change))


def test_too_many_steps_and_lanes_say_how_to_shorten(sleeper):
    def longer(flow):
        flow["after"] += flow["after"][:2]

    def wider(flow):
        flow["before"][1]["to"] = "lane0"
        flow["after"][1]["to"] = "lane1"

    assert any("at most 10. Keep" in p for p in problems(sleeper, "c11", longer))
    assert any("at most 5. Name a helper" in p for p in problems(sleeper, "c11", wider))


def test_empty_flow_is_refused(sleeper):
    repo, base, head, flow, rules = case(sleeper, "c11")
    assert "leave flow out" in check_flow({**flow, "before": [], "after": []}, rules, repo, base, head)[0]


@pytest.mark.parametrize(
    ("index", "condition"),
    [
        (2, 'body.ID == "QX-19-HOLD"'),
        (5, "logReady()"),
        # The reply is outside the condition; the status it sends is assigned under it.
        (7, 'body.ID == "QX-19-HOLD"'),
    ],
)
def test_a_condition_cannot_vanish(sleeper, index, condition):
    def drop(flow):
        del flow["after"][index]["when"]

    found = problems(sleeper, "c11", drop)
    assert len(found) == 1 and "has no when" in found[0] and repr(condition) in found[0]


def test_a_step_that_is_the_condition_needs_no_when(sleeper):
    """orders -> logReady is the call the condition itself makes."""

    def call(flow):
        flow["after"][5] = {**flow["after"][5], "to": "logReady", "text": "ask whether logging is ready"}
        del flow["after"][5]["when"]
        flow["after"][5]["citation"] = {**flow["after"][5]["citation"], "start_line": 42, "end_line": 42}

    assert problems(sleeper, "c11", call) == []


def test_python_lines_must_sit_inside_from(sleeper):
    repo, shas = sleeper
    base, head = shas["c01"]
    source = subprocess.run(
        ["git", "-C", repo, "show", f"{head}:python/desk/orders.py"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    line = next(n for n, text in enumerate(source, 1) if text.startswith("def "))
    name = source[line - 1][4:].split("(")[0]
    cite = {"file": "python/desk/orders.py", "start_line": line, "end_line": line, "commit": head}
    flow = {"trigger": "t", "before": [], "after": [step("elsewhere", name, citation=cite)]}
    assert "not inside the function elsewhere" in check_flow(flow, [], repo, base, head)[0]
    flow["after"][0]["from"] = "Caller"
    assert check_flow(flow, [], repo, base, head) == []


# ------------------------------------------------------------ conditions the page prints


QX = 'body.ID == "QX-19-HOLD"'
# Removing these whens is neither refused, printed nor covered by the name line: (case, side, step number).
UNSEEN = {
    # No rule lists the condition inside stashHold, which the flow names in a step's text only.
    ("c11", "before", 2),
    ("c11", "after", 2),
    # Another step on the same side still states the value.
    ("c11", "before", 4),
    ("c11", "after", 4),
}


def missing(notes, side):
    return [item["condition"] for item in notes.get(side, {}).get("missing", [])]


def test_every_removed_when_is_refused_printed_or_a_known_gap(sleeper):
    counts, unseen = {"refused": 0, "printed": 0, "named": 0, "unseen": 0}, set()
    for name in CASES:
        repo, base, head, flow, rules = case(sleeper, name)
        for side in ("before", "after"):
            for n, item in enumerate(flow[side]):
                if "when" not in item:
                    continue
                less = copy.deepcopy(flow)
                del less[side][n]["when"]
                if check_flow(less, rules, repo, base, head):
                    counts["refused"] += 1
                    continue
                notes = flow_notes(less, rules, repo, base, head)
                if set(missing(notes, side)) - set(missing(flow_notes(flow, rules, repo, base, head), side)):
                    counts["printed"] += 1
                elif item["from"] in notes.get(side, {}).get("unlisted", []):
                    counts["named"] += 1
                else:
                    counts["unseen"] += 1
                    unseen.add((name, side, n + 1))
    assert unseen == UNSEEN
    # "named": c05 before, where the report lists no before conditions under orders.
    assert counts == {"refused": 17, "printed": 0, "named": 4, "unseen": 4}


def test_a_deleted_paid_step_prints_its_condition(sleeper):
    repo, base, head, flow, rules = case(sleeper, "c11")
    assert missing(flow_notes(flow, rules, repo, base, head), "after") == []
    del flow["after"][7]
    assert check_flow(flow, rules, repo, base, head) == []
    assert missing(flow_notes(flow, rules, repo, base, head), "after") == [QX]


@pytest.mark.parametrize(("name", "side"), [("c05", "after"), ("c11", "before"), ("c11", "after")])
def test_a_wrong_when_prints_the_condition(sleeper, name, side):
    repo, base, head, flow, rules = case(sleeper, name)
    for item in (*flow["before"], *flow["after"]):
        if "when" in item:
            item["when"] = "the order is fine"
    assert QX in missing(flow_notes(flow, rules, repo, base, head), side)


def test_a_name_with_no_conditions_listed_is_named(sleeper):
    repo, base, head, flow, rules = case(sleeper, "c05")
    # A rule for orders exists, with no before conditions.
    assert "orders" in flow_notes(flow, rules, repo, base, head)["before"]["unlisted"]
    repo, base, head, flow, rules = case(sleeper, "c09")
    after = flow_notes(flow, rules, repo, base, head)["after"]
    assert "tokenLongEnough" in after["unlisted"] and "allowRequest" not in after["unlisted"]


def test_a_condition_that_calls_a_drawn_target_counts_as_shown(sleeper):
    repo, base, head, flow, rules = case(sleeper, "c09")
    shown = missing(flow_notes(flow, rules, repo, base, head), "after")
    assert "!tokenLongEnough(token)" not in shown and "len(token) >= minTokenLen" in shown


def test_missing_conditions_show_three_and_fold_the_rest():
    cite = {"file": "a.go", "start_line": 3, "function": "func f() {", "commit": "a" * 40}
    notes = {"missing": [{"condition": f"x{n} < 1", "citation": cite} for n in range(5)], "unlisted": ["b"]}
    flow = {"trigger": "t", "before": [], "after": [step("a", "b")]}
    page = BeautifulSoup(render({**flow_report(flow), "flow_notes": {"after": notes}}), "html.parser")
    block = page.select_one(".fl-missing")
    assert len(block.find("ul", recursive=False).select("li")) == 3
    assert len(block.select_one("details.fl-more").select("li")) == 2 and "x4 < 1" in block.get_text()
    assert "a.go:3" in block.get_text() and "func " not in block.get_text()
    assert page.select_one(".fl-unlisted").get_text() == "No conditions are listed under the name b."
    assert not BeautifulSoup(render(flow_report(flow)), "html.parser").select(".fl-missing, .fl-unlisted")


def test_save_writes_the_notes_and_ignores_a_drafted_one(sleeper):
    repo, range_, out, report = draft(sleeper, "c05")
    report["flow_notes"] = {"after": {"missing": [], "unlisted": ["invented"]}}
    assert save(out, report, repo, range_) == 0
    stored, page = saved(out)
    assert "invented" not in json.dumps(stored) and "Conditions not shown in these steps:" in page.get_text()


# ------------------------------------------------------------ pictures


def test_a_lane_keeps_its_place_and_unchanged_steps_have_no_box(sleeper):
    flow = case(sleeper, "c09")[3]
    page = BeautifulSoup(render(flow_report(flow)), "html.parser")
    before, after = page.select("section.flow svg")
    places = [{g.get_text(): g.rect["x"] for g in svg.select("g.fl-head")} for svg in (before, after)]
    assert len(places[0]) == 4 and len(places[1]) == 5
    assert all(places[1][name] == x for name, x in places[0].items())
    for group in (*before.select("g.fl-step"), *after.select("g.fl-step")):
        assert bool(group.rect) == (len(group["class"]) > 1)


@pytest.mark.parametrize("name", ["allowRequest", "tokenLongEnough", "a_long_function.name::here"])
def test_lane_names_break_at_their_parts(name):
    size, lines = flows.head_lines(name, 80)
    drawn = [text for line in lines for text, _ in line]
    assert "".join(drawn) == name and size <= flows.FONT
    breaks = {m.start() for m in flows._PARTS.finditer(name)}
    assert all(sum(map(len, drawn[:n])) in breaks for n in range(1, len(drawn)))


# ------------------------------------------------------------ save


def draft(sleeper, name="c11"):
    """(repo, range, run folder, draft report with its flow)."""
    repo, base, head, flow, _ = case(sleeper, name)
    report = baseline_report(name, base, head)
    report.pop("run")
    report["flow"] = flow
    return repo, f"{base}..{head}", f"{repo}/.code-manifest/run", report


def saved(out):
    with open(f"{out}/report.json", encoding="utf-8") as f:
        report = json.load(f)
    with open(f"{out}/report.html", encoding="utf-8") as f:
        return report, BeautifulSoup(f.read(), "html.parser")


def test_save_keeps_a_good_flow(sleeper):
    repo, range_, out, report = draft(sleeper)
    assert save(out, report, repo, range_) == 0
    stored, page = saved(out)
    assert stored["flow"]["trigger"] and "flow_omitted" not in stored
    assert len(page.select("section.flow svg")) == 2
    assert not page.select_one("section.flow details.diagram").has_attr("open")


@pytest.mark.parametrize(
    "spoil",
    [
        lambda f: f["after"][2].update(to="sendMail"),
        lambda f: f["after"][2].pop("text"),
        lambda f: f.update(trigger="A risky order."),
    ],
    ids=["step", "shape", "word"],
)
def test_save_retries_then_drops_the_flow_and_keeps_the_report(sleeper, capsys, spoil):
    repo, range_, out, report = draft(sleeper)
    spoil(report["flow"])
    for attempt in (1, 2):
        assert save(out, copy.deepcopy(report), repo, range_) == 1
        assert f"try {attempt} of 3" in capsys.readouterr().err
        stored, page = saved(out)
        assert stored["rules"] and "flow" not in stored and page.select_one("section.flow") is None
    assert save(out, copy.deepcopy(report), repo, range_) == 0
    stored, page = saved(out)
    assert stored["flow_omitted"] is True and LEFT_OUT in page.get_text()


def test_a_fixed_flow_after_a_failed_save_is_kept(sleeper):
    repo, range_, out, report = draft(sleeper)
    bad = copy.deepcopy(report)
    bad["flow"]["after"][2]["to"] = "sendMail"
    assert save(out, bad, repo, range_) == 1
    assert save(out, report, repo, range_) == 0
    assert "flow" in saved(out)[0]


def test_withdrawing_a_failed_flow_says_so(sleeper):
    repo, range_, out, report = draft(sleeper)
    bad = copy.deepcopy(report)
    bad["flow"]["after"][2]["to"] = "sendMail"
    assert save(out, bad, repo, range_) == 1
    del report["flow"]
    assert save(out, report, repo, range_) == 0
    assert saved(out)[0]["flow_omitted"] is True


def test_a_draft_cannot_claim_a_flow_was_left_out(sleeper):
    repo, range_, out, report = draft(sleeper)
    del report["flow"]
    report["flow_omitted"] = True
    assert save(out, report, repo, range_) == 0
    assert "flow_omitted" not in saved(out)[0]


# ------------------------------------------------------------ page


def test_without_flow_the_page_is_unchanged():
    """ui/index.html was rendered before flows existed."""
    assert render(load()) == (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    assert render({**load(), "flow_omitted": False}) == render(load())


def flow_report(flow):
    return {**load(), "flow": flow}


def test_the_text_list_holds_the_picture_steps(sleeper):
    flow = case(sleeper, "c11")[3]
    page = BeautifulSoup(render(flow_report(flow)), "html.parser")
    start, view = page.select("section.view")[:2]
    assert start.select_one(".gold") and view["id"] == "flow"
    lists, pictures = view.select("ol.steps"), view.select("svg")
    for side, ol, svg in zip(("before", "after"), lists, pictures, strict=True):
        items = ol.select("li")
        groups = svg.select("g.fl-step")
        assert len(items) == len(groups) == len(flow[side])
        assert svg["role"] == "img" and svg["aria-label"]
        for item, group, data in zip(items, groups, flow[side], strict=True):
            drawn = "".join(t.get_text() for t in group.select("text:not(.fl-num)")).replace(" ", "")
            said = item.b.get_text()
            assert drawn.casefold().endswith(said.replace(" ", "")[-20:].casefold())
            assert data["text"].casefold() == said.casefold()
            assert data["to"] in item.select_one(".ft").get_text()
            assert group.get("class") == ["fl-step", *item.get("class")[1:]]
    assert (
        "when the id is qx-19-hold reply with status “paid”"
        in " ".join(view.get_text(" ").split()).casefold()
    )


@pytest.mark.parametrize(
    ("side", "words"), [("before", "Nothing ran here before"), ("after", "This no longer runs")]
)
def test_an_empty_side_says_so(side, words):
    flow = {"trigger": "t", "before": [step("a", "b")], "after": [step("a", "b")], side: []}
    page = BeautifulSoup(render(flow_report(flow)), "html.parser")
    assert words in page.select_one("section.flow").get_text() and len(page.select("section.flow svg")) == 1


def test_hostile_names_and_text_are_escaped():
    flow = {"trigger": EVIL, "before": [], "after": [step(EVIL, "__X__" + EVIL, EVIL, when=EVIL)]}
    page = BeautifulSoup(render(flow_report(flow)), "html.parser")
    assert not page.select("script, img, iframe")
    assert EVIL in page.select_one("section.flow ol").get_text()


def test_long_words_are_cut_to_fit():
    name = "x" * 300
    flow = {"trigger": "t", "before": [], "after": [step(name, "b", name)]}
    plan = flows.layout(flow["after"], ["New"], flows.lane_order([], flow["after"]))
    box = plan["steps"][0]
    assert len(box["lines"]) > 5 and box["height"] > len(box["lines"]) * flows.LINE


@pytest.mark.parametrize("bad", [[], {"trigger": "t", "before": [{}], "after": []}])
def test_the_renderer_refuses_a_flow_it_cannot_draw(bad):
    with pytest.raises(ReportError):
        render(flow_report(bad))


def test_a_split_report_shows_the_flow_on_the_index_only():
    report = {**big(SPLIT_ABOVE + 1), "flow": {"trigger": "t", "before": [], "after": [step("a", "b")]}}
    pages = render_pages(report)
    assert [name for name, page in pages.items() if 'class="view flow' in page] == ["report.html"]
