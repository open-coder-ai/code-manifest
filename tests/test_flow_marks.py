"""The diagram marks only what changed, its warnings, the reader rounds and code in prose."""

import copy
import json
import subprocess

import pytest
from bs4 import BeautifulSoup
from flow_cases import CASES, build, flow_of
from test_render import EVIL, load

from code_manifest import cli, folders
from code_manifest import flow as flows
from code_manifest.changes import inspect_range
from code_manifest.cite import check_flow, flow_hints, unchanged_steps, unchanged_warnings
from code_manifest.ids import Store, resolve
from code_manifest.render import prose, render, rich

# ------------------------------------------------------------ helpers


def git(path, *args):
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false"]
    done = subprocess.run(["git", "-C", str(path), *identity, *args], capture_output=True, check=True)
    return done.stdout.decode().strip()


def repo_of(path, base_files, head_files):
    """A repository with one commit per side: (repo, base, head). None as a text deletes the file."""
    git(path, "init", "-q")
    commits = []
    for files in (base_files, head_files):
        for name, text in files.items():
            if text is None:
                (path / name).unlink()
                continue
            (path / name).parent.mkdir(parents=True, exist_ok=True)
            (path / name).write_bytes(text.encode("utf-8"))
        git(path, "add", "-A")
        git(path, "commit", "-q", "--allow-empty", "-m", "x")
        commits.append(git(path, "rev-parse", "HEAD"))
    return str(path), *commits


def step(source, target, text, commit, file, line, **more):
    cite = {"file": file, "start_line": line, "end_line": line, "commit": commit}
    return {"from": source, "to": target, "text": text, "citation": cite, **more}


def found(flow, repo, base, head):
    """(problems, numbers of unchanged New or Gone steps, warnings, hints) of a flow."""
    unchanged = unchanged_steps(flow, repo, base, head, inspect_range(repo, base, head))
    return (
        check_flow(flow, [], repo, base, head),
        unchanged,
        unchanged_warnings(flow, unchanged),
        flow_hints(flow),
    )


def report_of(flow):
    return {
        "schema_version": "1",
        "kind": "explain",
        "project": "p",
        "summary": "s",
        "rules": [],
        "flow": flow,
    }


def page_text(html):
    return " ".join(BeautifulSoup(html, "html.parser").get_text(" ").split())


# ------------------------------------------------------------ a wrong diagram, rebuilt with made-up names

BASE = """def scan(rows, store):
    seen = []
    for row in rows:
        if row.count == "-":
            store.skip(row)
            continue
        if row.mode != "160000":
            store.measure(row.oid)
        seen.append(row)
    store.log("done")
    return seen
"""
HEAD = BASE.replace(
    "    for row in rows:\n",
    '    for row in rows:\n        if store.absent(row.oid):\n            row.count = "-"\n',
).replace('store.log("done")', 'store.log("finished")')


@pytest.fixture(scope="module")
def shelf(tmp_path_factory):
    return repo_of(tmp_path_factory.mktemp("shelf"), {"shelf.py": BASE}, {"shelf.py": HEAD})


def wrong_flow(base, head):
    """Two unchanged steps only after, out of order, one step twice and a when of pasted code."""

    def old(target, text, line, **more):
        return step("scan", target, text, base, "shelf.py", line, **more)

    def new(target, text, line, **more):
        return step("scan", target, text, head, "shelf.py", line, **more)

    pasted = "when `if store.absent(row.oid)` is false"
    return {
        "trigger": "What happens when a shelf is scanned.",
        "before": [old("Network", "report that it is done", 10)],
        "after": [
            new("Database", "ask whether the item is absent", 4),
            new("Process", "measure the stored item", 10, when=pasted),
            new("Files", "leave out the unreadable row", 7),
            new("Database", "ask whether the item is absent", 4),
            new("Network", "report that it is finished", 12),
        ],
    }


def test_the_wrong_diagram_gets_every_warning(shelf):
    repo, base, head = shelf
    problems, unchanged, warnings, hints = found(
        flows.without_whens(wrong_flow(base, head)), repo, base, head
    )
    assert unchanged == {"after": [2, 3]}
    assert [w.split(":")[0] for w in warnings] == ["flow.after[1]", "flow.after[2]"]
    assert "did not change" in warnings[0] and "put the same step in flow.before" in warnings[0]
    assert any("flow.after[3]: repeats step [0]" in p for p in problems)
    assert any("step [2] (line 7) comes after step [1] (line 10)" in h for h in hints)
    assert any("flow.after[1]: when holds code" in h for h in hints)


def fixed_flow(base, head):
    """The same change, drawn as it is: the unchanged steps are in both lists."""
    flow = wrong_flow(base, head)
    skip = step("scan", "Files", "leave out the unreadable row", head, "shelf.py", 7)
    measure = step(
        "scan", "Process", "measure the stored item", head, "shelf.py", 10, when="the mode is not 160000"
    )
    log = flow["after"][4]
    flow["after"] = [flow["after"][0], skip, measure, log]
    before = [(skip, 5), (measure, 8)]
    flow["before"] = [
        {**s, "citation": {**s["citation"], "commit": base, "start_line": n, "end_line": n}}
        for s, n in before
    ] + flow["before"]
    return flow


def drafted(shelf, flow):
    """(save once, run folder) for a draft holding the flow."""
    repo, base, head = shelf
    out = f"{repo}/.code-manifest/run"
    draft = report_of(flow)

    def once():
        return cli.save(out, copy.deepcopy(draft), repo, f"{base}..{head}")

    return once, out


def saved(out):
    with open(f"{out}/report.json", encoding="utf-8") as f:
        report = json.load(f)
    with open(f"{out}/report.html", encoding="utf-8") as f:
        return report, f.read()


def test_a_warned_diagram_that_is_corrected_has_no_now_runs(shelf, capsys):
    once, out = drafted(shelf, wrong_flow(*shelf[1:]))
    assert once() == 1
    assert "try 1 of 3" in capsys.readouterr().err
    once, out = drafted(shelf, fixed_flow(*shelf[1:]))
    assert once() == 0
    err = capsys.readouterr().err
    assert "did not change" not in err and "NOT FINISHED" not in err
    report, html = saved(out)
    assert "unchanged" not in json.dumps(report.get("flow_notes", {}))
    assert "Now runs" not in page_text(html)


def test_a_wrong_diagram_kept_three_times_shows_now_runs(shelf, capsys):
    """A warning asks again and never costs the report or its diagram."""
    flow = wrong_flow(*shelf[1:])
    del flow["after"][3]  # the repeat is refused; only warnings are left
    once, out = drafted(shelf, flow)
    for attempt in (1, 2):
        assert once() == 1
        err = capsys.readouterr().err
        assert (
            f"its diagram are saved. Fix flow as listed above, or keep it, and save again (try {attempt} of 3)"
            in err
        )
        assert "flow" in saved(out)[0]
    assert once() == 0
    assert "NOT FINISHED" not in capsys.readouterr().err
    report, html = saved(out)
    assert report["flow_notes"]["after"]["unchanged"] == [2, 3] and "flow_omitted" not in report
    page = BeautifulSoup(html, "html.parser")
    after = page.select("section.flow ol.steps")[1]
    assert [b.get_text() for b in after.select(".rk2")] == ["New", "Now runs", "Now runs", "Changed"]
    assert "Now runs: these lines are not new; only the after steps list this." in page_text(html)
    assert "Now runs:" in page.select("section.flow svg")[1].get_text(" ").replace("  ", " ")
    # The pasted "when" is not said twice.
    assert "When when" not in page_text(html)
    assert "When" in after.get_text() and "<code>if store.absent(row.oid)</code> is false" in str(after)


def test_two_folders_mark_unchanged_lines_now_runs(tmp_path, monkeypatch, capsys):
    """Without git history the store is read, and launch names no folder of the earlier run there either."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    for name, text in (("v1", BASE), ("v2", HEAD)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "shelf.py").write_bytes(text.encode("utf-8"))
    sides = ["--before", str(tmp_path / "v1"), "--after", str(tmp_path / "v2")]
    launch = ["launch", "--repo", str(work), *sides]
    assert cli.main(launch) == 0
    store = Store(str(folders.store_path(str(work))))
    flow = wrong_flow(*(resolve(store, "refs/heads/" + side) for side in folders.SIDES))
    del flow["after"][3]
    run = work / ".code-manifest" / "run"
    run.mkdir(parents=True, exist_ok=True)
    (run / "draft-1.json").write_text(json.dumps(report_of(flow)), encoding="utf-8")
    save = ["save", str(run), "--repo", str(work), "--range", folders.RANGE]
    capsys.readouterr()
    assert cli.main([*save, "--from", str(run / "draft-1.json")]) == 1
    assert "scan → Files is marked New, but shelf.py lines 7-7 did not change" in capsys.readouterr().err
    report, html = saved(run)
    assert report["flow_notes"]["after"]["unchanged"] == [2, 3] and "Now runs" in page_text(html)
    assert cli.main(launch) == 0
    said = capsys.readouterr()
    assert "set the earlier run's files aside" in said.err and "earlier/" not in said.out + said.err


def test_a_diagram_withdrawn_after_warnings_is_not_called_left_out(shelf):
    flow = wrong_flow(*shelf[1:])
    del flow["after"][3]
    once, out = drafted(shelf, flow)
    assert once() == 1
    repo, base, head = shelf
    plain = report_of(flow)
    del plain["flow"]
    assert cli.save(out, plain, repo, f"{base}..{head}") == 0
    assert "flow_omitted" not in saved(out)[0]


def test_no_longer_runs_says_the_lines_are_still_there(shelf):
    repo, base, head = shelf
    flow = {
        "trigger": "t",
        "before": [step("scan", "Files", "leave out the row", base, "shelf.py", 5)],
        "after": [],
    }
    assert unchanged_steps(flow, repo, base, head, inspect_range(repo, base, head)) == {"before": [1]}
    notes = {"before": {"missing": [], "unlisted": [], "unchanged": [1]}}
    text = page_text(render({**load(), "flow": flow, "flow_notes": notes}))
    assert "No longer runs: these lines are still there; only the before steps list this." in text


def test_a_new_or_gone_step_with_a_changed_line_keeps_its_mark(shelf):
    repo, base, head = shelf
    flow = {
        "trigger": "t",
        "before": [step("scan", "Files", "a", base, "shelf.py", 10)],
        "after": [
            step("scan", "Files", "b", head, "shelf.py", 12),
            step("scan", "Database", "c", head, "shelf.py", 4),
        ],
    }
    assert unchanged_steps(flow, repo, base, head, inspect_range(repo, base, head)) == {}


# ------------------------------------------------------------ correct diagrams give no warning


@pytest.mark.parametrize("name", CASES)
def test_the_sleeper_flows_give_no_warning(tmp_path_factory, name):
    path = tmp_path_factory.mktemp("sleeper") / "repo"
    base, head = build(path)[name]
    problems, unchanged, warnings, hints = found(flow_of(name, base, head), str(path), base, head)
    assert (problems, unchanged, warnings, hints) == ([], {}, [], [])


def test_a_helper_newly_called_with_unchanged_lines(tmp_path):
    helper = "def keep_copy(order, disk):\n    disk.write(order)\n"
    base_text = helper + "\n\ndef take(order, disk):\n    return order\n"
    head_text = helper + "\n\ndef take(order, disk):\n    keep_copy(order, disk)\n    return order\n"
    repo, base, head = repo_of(tmp_path, {"a.py": base_text}, {"a.py": head_text})
    enter = step("Caller", "take", "take the order", base, "a.py", 5)
    flow = {
        "trigger": "t",
        "before": [enter],
        "after": [
            {**enter, "citation": {**enter["citation"], "commit": head}},
            step("take", "keep_copy", "keep a copy", head, "a.py", 6),
            step("keep_copy", "Files", "write the order", head, "a.py", 2),
        ],
    }
    problems, unchanged, warnings, hints = found(flow, repo, base, head)
    assert (problems, warnings, hints) == ([], [], [])
    # Its own lines are not new, so the page does not call it New.
    assert unchanged == {"after": [3]}


def test_a_condition_widened_above_an_unchanged_call(tmp_path):
    text = "def check(n, mail):\n    if n > 10:\n        mail.send(n)\n"
    repo, base, head = repo_of(tmp_path, {"a.py": text}, {"a.py": text.replace("10", "5")})
    flow = {
        "trigger": "t",
        "before": [step("check", "Network", "send the count", base, "a.py", 3, when="the count is over 10")],
        "after": [step("check", "Network", "send the count", head, "a.py", 3, when="the count is over 5")],
    }
    assert found(flow, repo, base, head) == ([], {}, [], [])


def test_a_loop_that_goes_back_to_an_earlier_line(tmp_path):
    text = "def walk(net, disk):\n    while True:\n        page = net.fetch()\n        disk.store(page)\n"
    repo, base, head = repo_of(tmp_path, {"a.py": text}, {"a.py": text + "        disk.flush()\n"})

    def steps(commit):
        return [
            step("walk", "Network", "fetch a page", commit, "a.py", 3),
            step("walk", "Files", "store the page", commit, "a.py", 4),
            step("walk", "Network", "fetch the next page", commit, "a.py", 3),
        ]

    flow = {"trigger": "t", "before": steps(base), "after": steps(head)}
    problems, unchanged, warnings, hints = found(flow, repo, base, head)
    assert (problems, unchanged, warnings) == ([], {}, [])
    # A hint only, which says a loop may do this; it costs no try.
    assert len(hints) == 2 and all("a loop may go back" in h for h in hints)
    out = f"{repo}/.code-manifest/run"
    assert cli.save(out, report_of(flow), repo, f"{base}..{head}") == 0


def test_a_function_moved_to_another_file(tmp_path):
    function = "def send(net, note):\n    net.post(note)\n"
    repo, base, head = repo_of(tmp_path, {"a.py": function}, {"a.py": None, "b.py": function})
    flow = {
        "trigger": "t",
        "before": [step("send", "Network", "post the note", base, "a.py", 2)],
        "after": [step("send", "Network", "post the note", head, "b.py", 2)],
    }
    assert found(flow, repo, base, head) == ([], {}, [], [])


@pytest.mark.parametrize(
    ("name", "base_text", "head_text"),
    [
        ("a.go", "package a\n", "package a\n\nfunc send() {\n\tpost()\n}\n"),
        # A file the floor skips has no hunks to read.
        (
            "vendor/a.go",
            "package a\n\nfunc send() {\n\tpost()\n}\n",
            "package a\n\nfunc send() {\n\tpost()\n}\n\n",
        ),
    ],
    ids=["new function", "skipped file"],
)
def test_lines_that_cannot_be_called_unchanged(tmp_path, name, base_text, head_text):
    repo, base, head = repo_of(tmp_path, {name: base_text}, {name: head_text})
    flow = {"trigger": "t", "before": [], "after": [step("send", "Network", "post", head, name, 4)]}
    assert unchanged_steps(flow, repo, base, head, inspect_range(repo, base, head)) == {}


@pytest.mark.parametrize("edit", ["        net.post()", "    net.post()  # once"], ids=["indent", "comment"])
def test_an_indent_or_comment_edit_counts_as_a_changed_line(tmp_path, edit):
    text = "def send(net):\n    net.post()\n"
    repo, base, head = repo_of(tmp_path, {"a.py": text}, {"a.py": text.replace("    net.post()", edit)})
    flow = {"trigger": "t", "before": [], "after": [step("send", "Network", "post", head, "a.py", 2)]}
    assert unchanged_steps(flow, repo, base, head, inspect_range(repo, base, head)) == {}


# ------------------------------------------------------------ words


@pytest.mark.parametrize(
    ("given", "shown"),
    [
        ("when the id is 4", "the id is 4"),
        ("When, when the id is 4", "the id is 4"),
        ("whenever it runs", "whenever it runs"),
        ("when", ""),
    ],
)
def test_a_leading_when_is_dropped(given, shown):
    assert flows.plain_when(given) == shown


@pytest.mark.parametrize(
    ("when", "code"),
    [
        ("`if set(oid) <= {0}` is false", True),
        ("if set(oid) is empty", True),
        ("if row.count == 0", True),
        ("if the id is QX-19-HOLD", False),
        ("if the total (with tax) is over 10", False),
        ("logReady() is true", False),
    ],
)
def test_pasted_code_in_when(when, code):
    flow = {"before": [], "after": [step("a", "Files", "x", "c", "a.py", 1, when=when)]}
    assert bool(flow_hints(flow)) is code


def test_backticks_show_as_code_and_stay_escaped():
    assert prose("run `a < b` now") == "run <code>a &lt; b</code> now"
    assert prose("an odd ` stays") == "an odd ` stays"
    assert prose("`one`and`two` `") == "<code>one</code>and<code>two</code> `"
    assert "<code>" not in prose("`split\nover lines`")
    hostile = prose("`" + EVIL + "` __X__")
    assert not BeautifulSoup(hostile, "html.parser").select("script, img") and "__X__" in hostile


def test_every_prose_field_shows_code_and_the_json_is_unchanged():
    report = load()
    report["summary"] = "Reads `sum` now"
    rule = report["rules"][0]
    rule["title"] = "Read `title` now"
    rule["explanation"] = {"text": "Calls `now` here."}
    rule["before"] = {"explanation": {"text": "Called `was` here."}}
    rule["example"] = {"text": "With `ex` in it."}
    report["note"] = "A `note`."
    report["flow"] = {
        "trigger": "A `trigger`.",
        "before": [],
        "after": [{"from": "a", "to": "b", "text": "call `it`", "when": "`x` is set"}],
    }
    kept = json.dumps(report)
    page = BeautifulSoup(render(report), "html.parser")
    shown = {code.get_text() for code in page.select("code")}
    assert {"sum", "title", "now", "was", "ex", "note", "trigger", "it", "x"} <= shown
    assert "`" not in page.select_one("section.flow").get_text() and json.dumps(report) == kept


def test_a_citation_is_kept_apart_from_the_sentences_beside_it():
    cite = {"cite": {"file": "a.py", "start_line": 1, "commit": "abcd"}}
    html = rich(["One.", cite, "Two.", cite, cite, ". Three (", cite, ")"], {})
    text = BeautifulSoup(html, "html.parser").get_text()
    assert text == "One. a.py:1 Two. a.py:1 a.py:1. Three (a.py:1)"


# ------------------------------------------------------------ reader rounds and launch


def test_later_reader_rounds_check_only_what_matters(tmp_path, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    said = {}
    for args in ([], ["--round", "1"], ["--round", "2"], ["--round", "3"]):
        assert cli.main(["reader-prompt", "--repo", str(tmp_path), *args]) == 0
        said[tuple(args[1:])] = capsys.readouterr().out
    assert said[()] == said[("1",)] and "Later round" not in said[()]
    assert said[("2",)] == said[("3",)] and said[("2",)].startswith(said[()])
    assert "No new style notes." in said[("2",)] and "never write, edit or save" in said[("3",)]
    with pytest.raises(SystemExit):
        cli.main(["reader-prompt", "--repo", str(tmp_path), "--round", "4"])
