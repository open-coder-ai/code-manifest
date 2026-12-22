"""No false mark on the first card, and settings changes that matter come first."""

import pytest
from test_floor import save
from test_regions import citation, commit_pair, decision, draft, rule
from test_truth import chips, entry, front, page_of, saved

from code_manifest import flow as flows
from code_manifest.changes import inspect_range
from code_manifest.defs import definitions

# 1. A condition the other version also holds was not rewritten

CHECKS = "def send(up, res):\n    if up:\n        note()\n    if up and res:\n        switch()\n"
ONE_GONE = "def send(up, res):\n    note()\n    if up and res:\n        switch()\n"


def conditions(tmp_path, before, after, old, new):
    tmp_path.mkdir(exist_ok=True)
    base, head = commit_pair(tmp_path, {"m.py": before}, {"m.py": after})
    olds = [decision(citation("m.py", base, line, "send"), text) for line, text in old]
    news = [decision(citation("m.py", head, line, "send"), text) for line, text in new]
    return saved(tmp_path, draft(entry("send", "m.py", olds, news)), base, head)


def test_a_line_that_stood_before_is_never_the_new_side_of_a_changed_check(tmp_path):
    report = conditions(
        tmp_path, CHECKS, ONE_GONE, [(2, "if up:"), (4, "if up and res:")], [(3, "if up and res:")]
    )
    assert "This check changed" not in front(report)
    assert "Changed" not in [chip for chip, _ in chips(report)]
    report = conditions(tmp_path / "two", CHECKS, ONE_GONE, [(2, "if up:")], [(3, "if up and res:")])
    assert "This check changed" not in front(report) and "no longer in the file" in front(report)
    assert sorted(chip for chip, _ in chips(report)) == ["Already there before", "Gone"]


@pytest.mark.parametrize(("old", "new"), [("if up:", "if up and res:"), ("if up and res:", "if up:")])
def test_a_check_that_gained_or_lost_a_part_is_still_changed(tmp_path, old, new):
    before = f"def send(up, res):\n    {old}\n        switch()\n"
    after = f"def send(up, res):\n    {new}\n        switch()\n"
    report = conditions(tmp_path, before, after, [(2, old)], [(2, new)])
    assert "This check changed" in front(report)
    assert [chip for chip, _ in chips(report)] == ["Changed"]


# 2. In a settings file a line that stands does not prove the behaviour

LOCK = "on: push\nconcurrency:\n  group: lock\nenv:\n  A: 1\n"
CANCELS = "on: push\nconcurrency:\n  group: lock\n  cancel-in-progress: true\nenv:\n  A: 1\n"


def queued(tmp_path, before, after, file="lock.yaml", side="before"):
    tmp_path.mkdir(exist_ok=True)
    base, head = commit_pair(tmp_path, {file: before}, {file: after})
    line = {"before": before, "after": after}[side].splitlines().index("  group: lock") + 1
    commit = base if side == "before" else head
    queue = {"operation": "queue", "target": "a new run", "citation": citation(file, commit, line)}
    wait = {"operation": "wait", "target": "for it", "citation": citation(file, base, 1)}
    old, new = ([queue], []) if side == "before" else ([wait], [queue])
    body = rule(
        f"concurrency ({file})", outcomes=new, before={"explanation": {"text": "Had it."}, "outcomes": old}
    )
    return saved(tmp_path, draft(body), base, head)


def said_of(report):
    """The chips of the rows about the new run."""
    return [chip for chip, row in chips(report) if "a new run" in row]


def test_a_setting_whose_block_changed_is_not_still_there(tmp_path):
    assert said_of(queued(tmp_path, LOCK, CANCELS)) == ["Before"]
    assert said_of(queued(tmp_path / "new", LOCK, CANCELS, side="after")) == ["Now"]


def test_a_setting_whose_block_is_unchanged_is_still_there(tmp_path):
    other = LOCK.replace("A: 1", "A: 2")
    assert said_of(queued(tmp_path, LOCK, other)) == ["Still there"]
    found = said_of(queued(tmp_path / "new", LOCK, other, side="after"))
    assert found == ["Already there before"]


def test_a_list_item_is_unchanged_whatever_the_step_beside_it_does(tmp_path):
    step = "      - run: docker login\n"
    before = "jobs:\n  release:\n    steps:\n" + step + "      - run: make publish\n"
    after = before.replace("make publish", "tool release")

    def shown(where, text):
        where.mkdir(exist_ok=True)
        base, head = commit_pair(where, {"r.yml": before}, {"r.yml": text})
        sent = {"operation": "send", "target": "the password", "citation": citation("r.yml", head, 4)}
        make = {"operation": "run", "target": "make", "citation": citation("r.yml", base, 5)}
        had = {"explanation": {"text": "Built."}, "outcomes": [make]}
        body = rule("jobs.release.steps (r.yml)", outcomes=[sent], before=had)
        rows = chips(saved(where, draft(body), base, head))
        return [chip for chip, row in rows if "password" in row]

    assert shown(tmp_path, after) == ["Already there before"]
    assert shown(tmp_path / "item", after.replace(step, step + "        if: false\n")) == ["Now"]


# 3. One call on both sides is one step that moved

RECORD = {"from": "send", "to": "Body.none", "text": "record that no body goes out"}
READ = {"from": "send", "to": "Network", "text": "read the reply"}
ASK = {"from": "send", "to": "Network", "text": "send the headers"}
BEFORE, AFTER = [ASK, READ, RECORD], [ASK, RECORD, READ]
CALL = ("body", ".", "none", "(", ")")


def test_the_same_call_on_both_sides_is_moved():
    old, new = flows.marks(BEFORE, AFTER)
    assert (old[2], new[1]) == ("Moved", "Moved")
    reworded = [ASK, {**RECORD, "text": "note the missing body"}, READ]
    code = ([("a",), ("b",), CALL], [("a",), (*CALL, ";", *CALL), ("b",)])
    old, new = flows.marks(BEFORE, reworded, code)
    assert (old[2], new[1]) == ("Moved", "Moved")


def test_another_call_of_the_same_function_stays_gone_and_new():
    other = ("body", ".", "none", "(", "why", ")")
    code = ([("a",), ("b",), CALL], [("a",), other, ("b",)])
    old, new = flows.marks(BEFORE, AFTER, code)
    assert (old[2], new[1]) == ("Gone", "New")
    reworded = [ASK, {**RECORD, "text": "note the missing body"}, READ]
    old, new = flows.marks(BEFORE, reworded)
    assert (old[2], new[1]) == ("Gone", "New")
    old, new = flows.marks([ASK, RECORD], [ASK])
    assert (old[1], new) == ("Gone", [""])


# 4. A function the change took out is listed as removed

SUITE = """class Upgrades {
  fun upgrade() {
    send(request())
    check(reply())
  }

  fun mustHaveAnEmptyBody() {
    val error = assertFails {
      build(body("Hello"))
    }
    assertThat(error).hasMessage("expected an empty body")
  }
}
"""
REPLACED = (
    SUITE[: SUITE.index("  fun mustHave")]
    + """  fun eventsWithABody() {
    upgradeWithBody()
    assertThat(listener.types()).containsExactly(
      Start::class,
      BodyStart::class,
      BodyEnd::class,
      End::class,
    )
  }
}
"""
)


def regions(tmp_path, before, after):
    base, head = commit_pair(tmp_path, {"T.kt": before}, {"T.kt": after})
    return {r["name"]: r["change"] for r in inspect_range(tmp_path, base, head).regions}


def test_a_deleted_function_replaced_by_another_is_listed_as_removed(tmp_path):
    found = regions(tmp_path, SUITE, REPLACED)
    assert found["Upgrades.mustHaveAnEmptyBody"] == "removed"
    assert found["Upgrades.eventsWithABody"] == "added"


@pytest.mark.parametrize(
    "after",
    [
        SUITE.replace("mustHaveAnEmptyBody", "rejectsABody"),
        SUITE.replace("mustHaveAnEmptyBody", "rejectsABody").replace('"Hello"', '"Bye"'),
    ],
)
def test_a_renamed_function_is_not_removed(tmp_path, after):
    assert "removed" not in regions(tmp_path, SUITE, after).values()


def test_a_renamed_one_line_function_is_not_removed(tmp_path):
    before = "fun withBody() = run(body(EMPTY), listener)\n"
    assert "removed" not in regions(tmp_path, before, before.replace("withBody", "withEmptyBody")).values()


# 5 and 6. Settings that matter come first, and each open card says it in words

WORKFLOW = """on: push
jobs:
  main:
    runs-on: ubuntu-latest
    steps:
      - run: make
"""
LOCKED = WORKFLOW.replace("on: push\n", "on: push\npermissions: {}\n")


def settings_report(tmp_path, before, after, name="line 2", line=2):
    base, head = commit_pair(tmp_path, {"ci.yaml": before}, {"ci.yaml": after})
    none = {"operation": "set", "target": "the rights to none", "citation": citation("ci.yaml", head, line)}
    said = {"text": "Jobs now get no rights. More follows."}
    body = rule(f"{name} (ci.yaml)", status="new", outcomes=[none], explanation=said)
    return saved(tmp_path, draft(body), base, head)


def test_a_changed_right_is_shown_by_its_line_under_the_entry_s_first_sentence(tmp_path):
    report = settings_report(tmp_path, WORKFLOW, LOCKED)
    [item] = page_of(report).select(".gold li:has(> .gname)")
    assert item.find("p").get_text() == "Jobs now get no rights."
    assert "New line: permissions: {}" in front(report)


def test_a_changed_value_is_said_as_was_and_now(tmp_path):
    report = settings_report(tmp_path, LOCKED.replace("{}", "write-all"), LOCKED)
    [line] = page_of(report).select(".gold .gfacts li")
    assert line.get_text().startswith("Setting changed: was permissions: write-all, now permissions: {}")


def test_a_setting_the_change_did_not_touch_is_not_listed(tmp_path):
    report = settings_report(
        tmp_path, LOCKED, LOCKED.replace("- run: make", "- run: make all"), "jobs.main.steps", 7
    )
    assert "settings" not in report["rules"][0]


def test_a_draft_cannot_write_the_settings_lines_itself(tmp_path):
    base, head = commit_pair(tmp_path, {"ci.yaml": WORKFLOW}, {"ci.yaml": LOCKED})
    body = rule("line 2 (ci.yaml)", status="new")
    body["settings"] = [
        {"kind": "rights", "now": "id-token: write", "citation": citation("ci.yaml", head, 2)}
    ]
    assert save(tmp_path, draft(body), base, head) in (0, 1)
    assert "id-token" not in front(saved(tmp_path, draft(body), base, head))


# 7. Names a reader can read


def test_a_block_s_name_says_each_key_once():
    text = "jobs:\n  tests:\n    steps:\n      - name: run\n        env:\n          A: 1\n"
    names = [d.name for d in definitions(text, "ci.yaml")]
    assert "jobs.tests.steps" in names and not any("jobs.jobs" in n for n in names)


def test_a_job_in_a_workflow_is_called_a_job():
    from code_manifest.render import named_jobs

    step = {"from": "main", "to": "Process", "text": "make"}
    cited = {**step, "citation": {"file": ".github/workflows/ci.yaml"}}
    assert named_jobs([cited], [])[0][0]["from"] == "job main"
    other = {**step, "citation": {"file": "main.go"}}
    assert named_jobs([other], [])[0][0]["from"] == "main"


# Case of a gone check that resembles a standing one: what its lines held is not "already there"


def test_a_line_under_a_gone_check_like_a_standing_one_stays_new(tmp_path):
    old = "def send(up, body):\n    if not up:\n        push(body)\n    if up and body:\n        switch()\n"
    new = "def send(up, body):\n    push(body)\n    if up and body:\n        switch()\n"
    base, head = commit_pair(tmp_path, {"m.py": old}, {"m.py": new})
    sent = {"operation": "send", "target": "the body", "citation": citation("m.py", head, 2, "send")}
    had = [decision(citation("m.py", base, 2, "send"), "if up:")]
    stands = [decision(citation("m.py", head, 3, "send"), "if up and body:")]
    report = saved(tmp_path, draft(entry("send", "m.py", had, stands, outcomes=[sent])), base, head)
    assert "Already there before" not in [chip for chip, row in chips(report) if "the body" in row]
    assert "New: send the body" in front(report)


CALLS = "def send(body):\n    headers()\n    reply()\n    body.none()\n"
EARLIER = "def send(body):\n    headers()\n    body.none()\n    reply()\n"


def test_save_calls_a_call_that_changed_its_place_moved(tmp_path):
    base, head = commit_pair(tmp_path, {"m.py": CALLS}, {"m.py": EARLIER})

    def step(commit, to, text, line):
        return {"from": "send", "to": to, "text": text, "citation": citation("m.py", commit, line, "send")}

    proposal = draft(rule("send (m.py)"))
    proposal["flow"] = {
        "trigger": "A request.",
        "before": [
            step(base, "headers", "send headers", 2),
            step(base, "reply", "read", 3),
            step(base, "body.none", "no body", 4),
        ],
        "after": [
            step(head, "headers", "send headers", 2),
            step(head, "body.none", "say there is none", 3),
            step(head, "reply", "read", 4),
        ],
    }
    page = page_of(saved(tmp_path, proposal, base, head))
    assert page.get_text().count("Moved") >= 2


# 9. An old line the diff left alone is never the "Was" of anything, and "Gone" needs proof


def outcome(commit, operation, target, line, file="m.py"):
    cite = citation(file, commit, line, "send" if file == "m.py" else None)
    return {"operation": operation, "target": target, "citation": cite}


def rows(tmp_path, before, after, old, new, file="m.py", name="send"):
    tmp_path.mkdir(exist_ok=True)
    base, head = commit_pair(tmp_path, {file: before}, {file: after})
    had = {"explanation": {"text": "Had it."}, "outcomes": [outcome(base, *o, file) for o in old]}
    body = rule(f"{name} ({file})", outcomes=[outcome(head, *o, file) for o in new], before=had)
    return chips(saved(tmp_path, draft(body), base, head))


def test_a_line_added_after_an_untouched_one_is_new_not_changed(tmp_path):
    before = "# Log\n\n- document the boundary change\n"
    after = before + "- document the wider reach\n"
    found = rows(
        tmp_path,
        before,
        after,
        [("document", "the boundary change", 3)],
        [("document", "the wider reach", 4)],
        "LOG.md",
        "# Log",
    )
    assert sorted(chip for chip, _ in found) == ["Before", "New"]


def test_a_line_that_was_rewritten_is_still_changed(tmp_path):
    before = "def send(body):\n    write(body)\n"
    after = "def send(body):\n    write(body.strip())\n"
    found = rows(tmp_path, before, after, [("write", "the body", 2)], [("write", "the trimmed body", 2)])
    assert [chip for chip, _ in found] == ["Changed"]


BUILD = "def send(body):\n    app = build(body)\n    keep(app)\n"


def test_an_old_outcome_whose_line_was_replaced_is_before_not_gone(tmp_path):
    after = BUILD.replace("app = build(body)", "app = lock(build(body))")
    found = rows(tmp_path, BUILD, after, [("build", "the app", 2)], [("freeze", "the app", 2)])
    assert [chip for chip, _ in found] == ["Before", "New"]


def test_an_old_outcome_whose_line_was_only_removed_is_gone(tmp_path):
    after = BUILD.replace("    app = build(body)\n", "")
    found = rows(tmp_path, BUILD, after, [("build", "the app", 2)], [("keep", "what was passed", 2)])
    assert [chip for chip, _ in found] == ["Gone", "New"]


# 10. What can now fail opens "Look at this first"


def who(text):
    return {
        "schema_version": "1",
        "sections": [{"type": "text", "heading": "Who notices", "text": text}],
    }


def test_the_who_notices_sentence_opens_the_front_box():
    from code_manifest.render import notice

    text = "Only maps with freeze on. An app there now stops with an error. Others behave as before."
    said = notice(who(text)["sections"])
    assert "Only maps with freeze on. An app there now stops with an error." in said
    assert "Others behave" not in said
    assert notice(who([{"code": "x"}, " callers see it. More."])["sections"]).count("More") == 0


@pytest.mark.parametrize("text", ["Nobody notices.", "Nothing changes for anyone.", ""])
def test_a_sentence_that_says_nobody_notices_is_left_out(text):
    from code_manifest.render import notice

    assert notice(who(text)["sections"]) == ""


def test_the_notice_stands_in_the_box_above_the_cards(tmp_path):
    base, head = commit_pair(tmp_path, {"ci.yaml": WORKFLOW}, {"ci.yaml": LOCKED})
    proposal = draft(rule("line 2 (ci.yaml)", status="new"))
    proposal["sections"] = who("Every job now stops with an error without rights.")["sections"]
    box = page_of(saved(tmp_path, proposal, base, head)).select_one(".gold")
    assert box.find("p", recursive=False).get_text() == "Every job now stops with an error without rights."


def test_a_report_saved_earlier_keeps_changed_where_the_new_line_holds_the_old():
    from code_manifest.render import compare_outcomes

    old = {"operation": "delete", "target": "three entries", "citation": citation("m.php", "a" * 40, 4)}
    old["found"] = citation("m.php", "b" * 40, 4)
    new = {"operation": "delete", "target": "four entries", "citation": citation("m.php", "b" * 40, 4)}
    assert compare_outcomes([old], [new])[1] == [(old, new)]
    beside = {**new, "citation": citation("m.php", "b" * 40, 5)}
    assert compare_outcomes([old], [beside])[1] == []


# Cards of one rank: key groups, then what publishes, then the summary's words


def front_titles(report):
    return [a.get_text() for a in page_of(report).select(".gold .gname")]


def workflows(tmp_path, names, summary):
    tmp_path.mkdir(exist_ok=True)
    before = dict.fromkeys(names, WORKFLOW)
    base, head = commit_pair(tmp_path, before, dict.fromkeys(names, LOCKED))
    rules = []
    for name, title in zip(names, ("Lock the first", "Lock the second"), strict=True):
        none = {"operation": "set", "target": "no rights", "citation": citation(name, head, 2)}
        rules.append(rule(f"line 2 ({name})", title=title, status="new", outcomes=[none]))
    return saved(tmp_path, {**draft(*rules), "summary": summary}, base, head)


def test_a_workflow_named_for_publishing_comes_first_among_equals(tmp_path):
    report = workflows(tmp_path, ("checks.yaml", "publish.yaml"), "Lock the first.")
    assert front_titles(report) == ["Lock the second", "Lock the first"]


def test_without_such_names_the_summary_words_still_order_equals(tmp_path):
    report = workflows(tmp_path, ("checks.yaml", "published.yaml"), "The second.")
    assert front_titles(report) == ["Lock the second", "Lock the first"]
    report = workflows(tmp_path / "two", ("checks.yaml", "tests.yaml"), "Nothing shared.")
    assert front_titles(report) == ["Lock the first", "Lock the second"]


# 9 from the other side: a new line the diff left alone is never the "Now" of a change


STEPS = "jobs:\n  main:\n    steps:\n      - run: make check\n      - uses: lite-action\n"


def run_step(commit, target, line):
    return {"operation": "run", "target": target, "citation": citation("ci.yaml", commit, line)}


def test_a_removed_step_is_not_changed_into_the_step_that_stayed(tmp_path):
    after = STEPS.replace("      - uses: lite-action\n", "")
    base, head = commit_pair(tmp_path, {"ci.yaml": STEPS}, {"ci.yaml": after})
    had = {"explanation": {"text": "Had it."}, "outcomes": [run_step(base, "the action after the checks", 5)]}
    stays = run_step(head, "the checks, with no step after", 4)
    body = rule("jobs.main.steps (ci.yaml)", outcomes=[stays], before=had)
    report = saved(tmp_path, draft(body), base, head)
    assert sorted(chip for chip, _ in chips(report)) == ["Already there before", "Gone"]
    assert "Changed" not in front(report) and "Gone: run the action" in front(report)


def test_the_one_new_line_of_an_operation_is_still_changed(tmp_path):
    after = STEPS.replace("uses: lite-action", "run: make report")
    base, head = commit_pair(tmp_path, {"ci.yaml": STEPS}, {"ci.yaml": after})
    had = {"explanation": {"text": "Had it."}, "outcomes": [run_step(base, "the action", 5)]}
    body = rule("jobs.main.steps (ci.yaml)", outcomes=[run_step(head, "the report", 5)], before=had)
    assert [chip for chip, _ in chips(saved(tmp_path, draft(body), base, head))] == ["Changed"]


def test_an_untouched_check_is_not_the_now_of_a_narrowed_one(tmp_path):
    old = "def send(up, res):\n    if up and res:\n        note()\n    if up:\n        switch()\n"
    new = "def send(up, res):\n    if up:\n        switch()\n"
    report = conditions(tmp_path, old, new, [(2, "if up and res:")], [(2, "if up:")])
    assert "Changed" not in [chip for chip, _ in chips(report)]
