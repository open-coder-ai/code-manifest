"""The next round of labels that said more, or less, than the diff shows: one group of tests a fault."""

from test_floor import run_dir, save
from test_install import PLUGIN
from test_regions import citation, commit_pair, decision, draft, rule
from test_truth import chips, front, page_of, saved

from code_manifest import cli
from code_manifest.render import moved_labels

# A. The footer counts every turn, whatever is saved between them


def footer(path):
    page = (run_dir(path) / "code-manifest-report.html").read_text(encoding="utf-8")
    return page[page.index("Explainer use:") :].split("<")[0]


def measure(path, tokens, tools, ms):
    argv = ["usage", str(run_dir(path)), "--total-tokens", str(tokens), "--tool-uses", str(tools)]
    assert cli.main([*argv, "--duration-ms", str(ms)]) == 0


def test_the_footer_counts_every_turn_through_save_and_usage(tmp_path):
    base, head = commit_pair(tmp_path, {"a.txt": "a\n"}, {"a.txt": "b\n"})
    launch = ["launch", "--repo", str(tmp_path), "--range", f"{base}..{head}"]
    assert cli.main(launch) == 0
    assert save(tmp_path, draft(rule("line 1 (a.txt)")), base, head) == 0
    measure(tmp_path, 100, 16, 76000)
    assert save(tmp_path, draft(rule("line 1 (a.txt)")), base, head) == 0
    assert "100 tokens, 16 tool calls, 76 s" in footer(tmp_path)
    measure(tmp_path, 50, 2, 34000)
    assert cli.main(["finish", "--repo", str(tmp_path)]) == 0
    assert footer(tmp_path) == "Explainer use: 150 tokens, 18 tool calls, 110 s (explainer, 2 turns)"

    assert cli.main(launch) == 0
    assert save(tmp_path, draft(rule("line 1 (a.txt)")), base, head) == 0
    assert footer(tmp_path) == "Explainer use: unmeasured"
    measure(tmp_path, 7, 1, 1000)
    assert footer(tmp_path) == "Explainer use: 7 tokens, 1 tool call, 1 s"


# B. "Look at this first" says what the change does


def change(operation, target, commit, line, file="shop.py"):
    return {"operation": operation, "target": target, "citation": citation(file, commit, line)}


def entry_of(name, file, **body):
    return {**rule(f"{name} ({file})", **body), "title": name, "behaviour": "changed"}


def lines_of_box(report):
    box = page_of(report).select_one(".gold")
    return [a.get_text(strip=True) for a in box.select("a.gname")] if box else []


def test_a_change_with_only_another_value_stands_in_the_box(tmp_path):
    before, after = 'def tag():\n    set_label("OLD")\n', 'def tag():\n    set_label(word("old"))\n'
    base, head = commit_pair(tmp_path, {"shop.py": before}, {"shop.py": after})
    body = entry_of(
        "tag",
        "shop.py",
        explanation={"text": "The label can now be translated."},
        outcomes=[change("set", "a translated label", head, 2)],
        before={
            "explanation": {"text": "It was English."},
            "outcomes": [change("set", "an English label", base, 2)],
        },
    )
    report = saved(tmp_path, draft(body), base, head)
    assert lines_of_box(report) == ["tag"]
    assert "a translated label" in front(report)


def test_the_box_is_empty_only_when_every_entry_is_unchanged(tmp_path):
    base, head = commit_pair(tmp_path, {"shop.py": "a = 1\n"}, {"shop.py": "a = 2\n"})
    quiet = {**entry_of("same", "shop.py"), "behaviour": "unchanged"}
    assert lines_of_box(saved(tmp_path, draft(quiet), base, head)) == []
    loud = entry_of("other", "shop.py", explanation={"text": "Prices are now doubled for members."})
    report = saved(tmp_path, draft(quiet, loud), base, head)
    assert lines_of_box(report) == ["other"]
    assert "Prices are now doubled for members." in front(report)


def test_the_box_orders_by_kind_and_leaves_tests_out_when_the_product_changed(tmp_path):
    before = (
        "def pay(a):\n    if a > 5:\n        go(a)\n\n\n"
        "def show(a):\n    return a\n\n\ndef ask(a):\n    return a\n"
    )
    after = (
        "def pay(a):\n    go(a)\n\n\ndef show(a):\n    if a:\n        return a\n\n\n"
        "def ask(a):\n    return fetch(a)\n"
    )
    test = "def test_pay():\n    pay(1)\n"
    base, head = commit_pair(
        tmp_path,
        {"shop.py": before, "tests/test_shop.py": test},
        {"shop.py": after, "tests/test_shop.py": test.replace("1", "2")},
    )
    rules = [
        entry_of("test_pay", "tests/test_shop.py", explanation={"text": "Pays two."}),
        entry_of("notes", "README.md", explanation={"text": "Documents the new call."}),
        entry_of("show", "shop.py", decisions=[decision(citation("shop.py", head, 6), "if a:")], before={}),
        entry_of("ask", "shop.py", outcomes=[change("send", "the order to a server", head, 11)]),
        entry_of(
            "pay",
            "shop.py",
            before={"decisions": [decision(citation("shop.py", base, 2), "if a > 5:")]},
        ),
    ]
    report = saved(tmp_path, draft(*rules), base, head)
    assert lines_of_box(report) == ["pay", "ask", "show", "notes"]
    assert page_of(report).select_one(".gold details summary").get_text() == "1 more"


def test_a_check_moved_into_a_helper_does_not_outrank_the_changed_value(tmp_path):
    old = "def tag(why):\n    if why:\n        put('OLD', why)\n"
    new = "def tag(why):\n    put(label(why))\n\n\ndef label(why):\n    if why:\n        return why\n"
    base, head = commit_pair(tmp_path, {"shop.py": old}, {"shop.py": new})
    helper = entry_of(
        "label",
        "shop.py",
        explanation={"text": "Builds the label."},
        decisions=[decision(citation("shop.py", head, 6), "if why:")],
    )
    changed = entry_of(
        "tag",
        "shop.py",
        outcomes=[change("set", "a translated label", head, 2)],
        before={
            "decisions": [decision(citation("shop.py", base, 2), "if why:")],
            "outcomes": [change("set", "an English label", base, 3)],
        },
    )
    proposal = {**draft({**helper, "status": "new"}, changed), "summary": "The label is built in one place."}
    report = saved(tmp_path, proposal, base, head)
    assert lines_of_box(report) == ["tag", "label"]
    assert "New condition" not in front(report)


def test_within_one_kind_the_entry_the_summary_is_about_comes_first(tmp_path):
    base, head = commit_pair(tmp_path, {"shop.py": "a = 1\n"}, {"shop.py": "a = 2\n"})
    rules = [
        entry_of("first", "shop.py", explanation={"text": "Adds an internal counter."}),
        entry_of("second", "shop.py", explanation={"text": "Coupons are refused after midnight."}),
    ]
    proposal = {**draft(*rules), "summary": "Coupons are now refused after midnight."}
    assert lines_of_box(saved(tmp_path, proposal, base, head)) == ["second", "first"]


# C. "Moved" only when the old lines are gone and nothing else claims them


def test_one_old_check_that_two_new_places_hold_is_not_said_to_come_from_it(tmp_path):
    old = "def build(flag):\n    if isinstance(flag, str):\n        return flag\n    return ''\n"
    new = (
        "def build(flag):\n    return label(flag) + suffix(flag)\n\n\n"
        "def label(flag):\n    if isinstance(flag, str):\n        return flag\n    return ''\n\n\n"
        "def suffix(flag):\n    if isinstance(flag, str):\n        return flag\n    return ''\n"
    )
    base, head = commit_pair(tmp_path, {"shop.py": old}, {"shop.py": new})
    check = "if isinstance(flag, str):"
    rules = [
        entry_of(
            "build",
            "shop.py",
            before={"decisions": [decision(citation("shop.py", base, 2, "build"), check)]},
        ),
        {
            **rule("label (shop.py)", decisions=[decision(citation("shop.py", head, 6, "label"), check)]),
            "status": "new",
        },
        {
            **rule("suffix (shop.py)", decisions=[decision(citation("shop.py", head, 12, "suffix"), check)]),
            "status": "new",
        },
    ]
    report = saved(tmp_path, draft(*rules), base, head)
    assert [chip for chip, _ in chips(report, 0)] == ["Moved"]
    assert "Moved to label and suffix" in chips(report, 0)[0][1]
    for n in (1, 2):
        assert "Moved from" not in " ".join(text for _, text in chips(report, n))


def test_a_new_call_with_other_arguments_has_not_moved(tmp_path):
    old = "def env(name):\n    return read(name)\n\n\ndef setup():\n    env('P')\n"
    new = "def env(name):\n    return read(name)\n\n\ndef setup():\n    read('P', True)\n"
    base, head = commit_pair(tmp_path, {"shop.py": old}, {"shop.py": new})
    proposal = draft(rule("setup (shop.py)"))

    def step(source, commit, line):
        cite = citation("shop.py", commit, line, source)
        return {"from": source, "to": "Process", "text": "read the setting", "citation": cite}

    proposal["flow"] = {
        "trigger": "When it starts.",
        "before": [step("env", base, 2)],
        "after": [step("setup", head, 6)],
    }
    report = saved(tmp_path, proposal, base, head)
    marks = page_of(report).select_one("section.flow").get_text(" ", strip=True)
    assert "Moved" not in marks


def test_a_call_whose_old_lines_are_still_there_has_not_moved(tmp_path):
    old = "def env():\n    return read('P')\n\n\ndef setup():\n    env()\n"
    new = "def env():\n    return read('P')\n\n\ndef setup():\n    read('P')\n"
    base, head = commit_pair(tmp_path, {"shop.py": old}, {"shop.py": new})
    proposal = draft(rule("setup (shop.py)"))

    def step(source, commit, line):
        cite = citation("shop.py", commit, line, source)
        return {"from": source, "to": "Process", "text": "read the setting", "citation": cite}

    proposal["flow"] = {
        "trigger": "When it starts.",
        "before": [step("env", base, 2)],
        "after": [step("setup", head, 6)],
    }
    report = saved(tmp_path, proposal, base, head)
    assert "Moved" not in page_of(report).select_one("section.flow").get_text(" ", strip=True)


def test_a_step_that_only_changed_its_place_names_no_other_function():
    step = {"to": "count", "text": "drop the count"}
    before = [{**step, "from": "set_one"}, {**step, "from": "set_two"}]
    assert moved_labels(before, ["Moved", "Moved"], before, "to") == ["Moved", "Moved"]


# D. A line whose value was set differently is not "already there", and one test is one row


def test_a_line_whose_value_is_set_differently_before_is_not_already_there(tmp_path):
    old = "def feed(buf):\n    if buf[0] == 1:\n        buf = buf[1:]\n    keep(buf)\n"
    new = "def feed(buf):\n    keep(buf)\n"
    base, head = commit_pair(tmp_path, {"shop.py": old}, {"shop.py": new})
    sent = change("send", "the bytes to keep", head, 2)
    report = saved(tmp_path, draft(entry_of("feed", "shop.py", outcomes=[sent], before={})), base, head)
    body = entry_of(
        "feed",
        "shop.py",
        outcomes=[sent],
        before={"decisions": [decision(citation("shop.py", base, 2, "feed"), "if buf[0] == 1:")]},
    )
    report = saved(tmp_path, draft(body), base, head)
    assert "Already there before" not in [chip for chip, _ in chips(report)]
    assert "New" in [chip for chip, _ in chips(report)]


def test_a_name_the_line_itself_sets_does_not_make_it_new(tmp_path):
    old = "def take(box):\n    got = box.open()\n    got = box.read()\n    keep(got)\n"
    new = "def take(box):\n    got = box.read()\n    keep(got)\n"
    base, head = commit_pair(tmp_path, {"shop.py": old}, {"shop.py": new})
    read = change("read", "the next item of the box", head, 2)
    body = entry_of("take", "shop.py", outcomes=[read], before={"explanation": {"text": "Opened it."}})
    body["before"]["decisions"] = [decision(citation("shop.py", base, 2, "take"), "box.open()")]
    assert "Already there before" in [chip for chip, _ in chips(saved(tmp_path, draft(body), base, head))]


def test_the_values_are_read_from_the_line_of_the_condition_not_the_first_cited(tmp_path):
    old = "def take(box):\n    got = box.read()\n    if got:\n        keep(got)\n"
    new = "def take(box):\n    log(box)\n    got = box.read()\n    if got:\n        keep(got)\n"
    base, head = commit_pair(tmp_path, {"shop.py": old}, {"shop.py": new})
    cite = {**citation("shop.py", head, 3, "take"), "end_line": 4}
    body = entry_of("take", "shop.py", decisions=[decision(cite, "if got:")])
    body["before"] = {"decisions": [decision(citation("shop.py", base, 3, "take"), "box.read()")]}
    body["before"]["decisions"][0]["citation"]["start_line"] = 2
    assert "Already there before" in [chip for chip, _ in chips(saved(tmp_path, draft(body), base, head))]


def test_a_line_whose_value_is_stepped_before_is_new_in_a_c_function(tmp_path):
    old = "void feed(char *buf) {\n  if (*buf) {\n    buf++;\n  }\n  keep->text = buf;\n}\n"
    new = "void feed(char *buf) {\n  keep->text = buf;\n}\n"
    base, head = commit_pair(tmp_path, {"shop.c": old}, {"shop.c": new})
    sent = change("set", "the text to keep", head, 2, "shop.c")
    body = entry_of("feed", "shop.c", outcomes=[sent], before={})
    body["before"] = {"decisions": [decision(citation("shop.c", base, 2), "if (*buf)")]}
    assert "Already there before" not in [chip for chip, _ in chips(saved(tmp_path, draft(body), base, head))]


def test_one_test_written_into_a_choice_is_one_row(tmp_path):
    old = "def make(note):\n    if note is not None:\n        text = note\n    return text\n"
    new = "def make(note):\n    text = note if note is not None else 'x'\n    return text\n"
    base, head = commit_pair(tmp_path, {"shop.py": old}, {"shop.py": new})
    body = entry_of(
        "make",
        "shop.py",
        decisions=[decision(citation("shop.py", head, 2, "make"), "if note is not None else 'x'")],
        before={"decisions": [decision(citation("shop.py", base, 2, "make"), "if note is not None:")]},
    )
    found = [chip for chip, _ in chips(saved(tmp_path, draft(body), base, head))]
    assert found == ["Still there"]


# E. No hint to say the same lines in other words


def test_save_never_asks_for_the_same_words(tmp_path, capsys):
    text = "def run(n):\n    drop(n)\n"
    base, head = commit_pair(tmp_path, {"shop.py": text}, {"shop.py": text + "\nX = 1\n"})
    proposal = draft(rule("run (shop.py)"))

    def step(words, commit):
        return {"from": "run", "to": "drop", "text": words, "citation": citation("shop.py", commit, 2, "run")}

    proposal["flow"] = {
        "trigger": "t",
        "before": [step("drop the count", base)],
        "after": [step("throw the count away", head)],
    }
    assert save(tmp_path, proposal, base, head) == 0
    assert "other words" not in capsys.readouterr().err


# F. The explainer is told to read on after the line it cites


def test_the_explainer_is_asked_to_follow_old_code():
    said = "For what the old code did, follow the calls after the line you cite: a later line may undo it."
    for name in (
        "code_manifest/prompt_templates/explainer.md",
        "agents/explainer.md",
        "copilot/agents/code-manifest-explainer.agent.md",
    ):
        assert said in " ".join((PLUGIN / name).read_text(encoding="utf-8").split()), name


def test_the_explainer_is_asked_to_quote_a_text_as_it_stands():
    quoted = "A text in the code, such as a test's input: copy it in backticks; never describe what is in it."
    title = 'A title says what is tried ("a messy title"), not what the text holds.'
    for name in (
        "code_manifest/prompt_templates/explainer.md",
        "agents/explainer.md",
        "copilot/agents/code-manifest-explainer.agent.md",
    ):
        text = " ".join((PLUGIN / name).read_text(encoding="utf-8").split())
        assert quoted in text and title in text, name


# G. A table's cells name their column on a phone


def test_each_table_cell_carries_its_column_name(tmp_path):
    base, head = commit_pair(tmp_path, {"a.txt": "a\n"}, {"a.txt": "b\n"})
    table = {
        "type": "table",
        "heading": "What happens",
        "columns": ["Input", "`Before`", "Now"],
        "rows": [["a", "kept", "dropped"]],
    }
    proposal = {**draft(rule("line 1 (a.txt)")), "sections": [table]}
    cells = page_of(saved(tmp_path, proposal, base, head)).select("td")
    assert [td["data-label"] for td in cells] == ["Input", "Before", "Now"]
    css = (PLUGIN / "code_manifest" / "templates" / "styles.css").read_text(encoding="utf-8")
    assert "td::before{content:attr(data-label)" in css


def test_a_quoted_text_keeps_its_spaces_on_the_page():
    css = (PLUGIN / "code_manifest" / "templates" / "styles.css").read_text(encoding="utf-8")
    [rule] = [line for line in css.splitlines() if line.startswith("code{")]
    assert "white-space:break-spaces" in rule


# From review: documents behind code, a removal that says something, a short fold


def test_documents_stay_under_more_when_code_changed(tmp_path):
    base, head = commit_pair(tmp_path, {"shop.py": "a = 1\n"}, {"shop.py": "a = 2\n"})
    code = entry_of("code", "shop.py", explanation={"text": "Doubles the price."})
    notes = entry_of("notes", "README.md", explanation={"text": "Says the price is doubled."})
    page = page_of(saved(tmp_path, draft(notes, code), base, head))
    assert [a.get_text() for a in page.select_one(".gold > ul").select("a.gname")] == ["code"]
    assert [a.get_text() for a in page.select(".gold details a.gname")] == ["notes"]


def test_removed_code_says_what_it_did(tmp_path):
    old = "if limit > 3:\n    stop()\nkeep()\n"
    base, head = commit_pair(tmp_path, {"shop.py": old}, {"shop.py": "keep()\n"})
    gone = {
        **entry_of("line 1", "shop.py"),
        "status": "missing",
        "before": {
            "explanation": {"text": "Stopped the sale above three items. It was silent."},
            "decisions": [decision(citation("shop.py", base, 1), "if limit > 3:")],
        },
    }
    said = front(saved(tmp_path, draft(gone), base, head))
    assert "Before: Stopped the sale above three items." in said
    assert "Code removed" not in said and "It was silent" not in said


def test_the_fold_holds_seven_and_counts_the_rest(tmp_path):
    base, head = commit_pair(tmp_path, {"shop.py": "a = 1\n"}, {"shop.py": "a = 2\n"})
    rules = [entry_of(f"part{n}", "shop.py", explanation={"text": "Changed."}) for n in range(15)]
    page = page_of(saved(tmp_path, draft(*rules), base, head))
    fold = page.select_one(".gold details")
    assert fold.summary.get_text() == "12 more" and len(fold.select("a.gname")) == 7
    rest = fold.select_one("p a")
    assert rest.get_text() == "5 more under the files in the list"
    target = rest["href"].lstrip("#")
    assert page.find(id=target) and target not in [a["href"][1:] for a in page.select(".gold a.gname")]
