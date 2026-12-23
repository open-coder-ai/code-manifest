"""Labels say no more than the diff shows: one group of tests for each fault seen in runs of 0.4.12."""

import json

import pytest
from bs4 import BeautifulSoup
from test_floor import git, run_dir, save
from test_regions import citation, commit_pair, decision, draft, floor, rule

from code_manifest import cli
from code_manifest.pairing import rewritten
from code_manifest.render import render


def saved(path, proposal, base, head):
    """Save a draft and return the report."""
    assert save(path, proposal, base, head) in (0, 1)
    return json.loads((run_dir(path) / "report.json").read_text(encoding="utf-8"))


def page_of(report):
    return BeautifulSoup(render(report), "html.parser")


def front(report):
    box = page_of(report).select_one(".gold")
    return box.get_text(" ", strip=True) if box else ""


def chips(report, n=0):
    """(chip, text) of each row of an entry."""
    entry = page_of(report).select("section.entry")[n]
    rows = entry.select(".rows > li")
    return [(li.find("span").get_text(strip=True), li.get_text(" ", strip=True)) for li in rows]


def entry(name, file, before=(), after=(), **more):
    body = {
        "decisions": list(after),
        "before": {"explanation": {"text": "Did it."}, "decisions": list(before)},
    }
    return rule(f"{name} ({file})", **{**body, **more})


# 1. A narrowed or rewritten condition

SAME_CONDITION = [
    ("strict is True", "strict is True and use_default"),
    ("label.isBlank()", "label.isBlank() && !looksLikeLink(node.value())"),
    ("tag.nset", "(wanted && tag.nset) || (!wanted && tag.pset)"),
    ('hit ? path : ""', 'hit && !isLink(path) ? path : ""'),
    ("limit >= 5", "limit > 5"),
    ("retries < 3", "retries < 5"),
    ("ready", "!ready"),
    ('kind == "admin"', 'kind.lower() == "admin"'),
    ("port > 0", "config.port > 0"),
    ("first || second", "second || first"),
]
OTHER_CONDITION = [
    ("user.active", "user.admin"),
    ("port == 0", "port > 65535"),
    ("len(items) == 0", "len(extra) == 0"),
    ("count > 10", "count < 0"),
    ("err != nil && a", "err != nil && b"),
    ('mode == "fast"', 'mode == "debug"'),
    ("user", "user.admin"),
    ("token is None", "token in seen"),
    ("items.isEmpty()", "users.isEmpty()"),
]


@pytest.mark.parametrize(("old", "new"), SAME_CONDITION)
def test_one_condition_written_again_is_paired(old, new):
    assert rewritten(old, new)


@pytest.mark.parametrize(("old", "new"), OTHER_CONDITION)
def test_two_checks_that_share_a_name_are_not_paired(old, new):
    assert not rewritten(old, new)


def test_a_narrowed_condition_is_one_changed_row_and_not_in_the_front_box(tmp_path):
    before = "def pick(verify):\n    if verify is True:\n        return 1\n"
    after = before.replace("verify is True:", "verify is True and use_default:")
    base, head = commit_pair(tmp_path, {"m.py": before}, {"m.py": after})
    old = decision(citation("m.py", base, 2, "pick"), "if verify is True:")
    new = decision(citation("m.py", head, 2, "pick"), "if verify is True and use_default:")
    report = saved(tmp_path, draft(entry("pick", "m.py", [old], [new])), base, head)
    [(chip, text)] = chips(report)
    assert chip == "Changed" and "Was" in text and "and use_default" in text
    assert "removed" not in front(report)


GO_CHECKS = """package flags

func Store(f *Flag, val string) error {
	if f.pending {
		reset(f)
	}
	if err := f.value.Set(val); err != nil {
		return err
	}
	if f.gone {
		return nil
	}
	return nil
}
"""
GO_MOVED = """package flags

func Store(f *Flag, val string) error {
	if f.pending {
		reset(f)
	} else {
		if err := f.value.Set(val); err != nil {
			return err
		}
	}
	return nil
}
"""


def test_a_condition_still_in_the_file_is_not_gone_and_a_removed_one_is_said(tmp_path):
    base, head = commit_pair(tmp_path, {"flags.go": GO_CHECKS}, {"flags.go": GO_MOVED})
    old = [
        decision(citation("flags.go", base, 7), "if err := f.value.Set(val); err != nil {"),
        decision(citation("flags.go", base, 10), "if f.gone {"),
    ]
    report = saved(tmp_path, draft(entry("Store", "flags.go", old)), base, head)
    assert sorted(chip for chip, _ in chips(report)) == ["Gone", "Still there"]
    assert front(report).count("This line is no longer in the file") == 1 and "f.gone" in front(report)
    assert "Set(val)" not in front(report)


def test_an_outcome_whose_lines_both_versions_hold_is_not_new(tmp_path):
    step = "      - run: echo $SECRET | docker login --password-stdin\n"
    before = "jobs:\n  release:\n    steps:\n" + step + "      - run: make publish\n"
    after = "jobs:\n  release:\n    steps:\n" + step + "      - run: tool release\n"
    base, head = commit_pair(tmp_path, {"release.yml": before}, {"release.yml": after})
    body = rule(
        "jobs.release.steps (release.yml)",
        outcomes=[
            {"operation": "send", "target": "the password", "citation": citation("release.yml", head, 4)}
        ],
        before={
            "explanation": {"text": "Built."},
            "outcomes": [
                {"operation": "run", "target": "make", "citation": citation("release.yml", base, 5)}
            ],
        },
    )
    report = saved(tmp_path, draft(body), base, head)
    assert "the password" not in front(report)
    assert ("Already there before" in [c for c, _ in chips(report)]) and (
        "New" not in [c for c, _ in chips(report)]
    )


# 2. A region is named by a definition line, else by its lines

ADDED_FUNCTION = {
    "a.go": (
        "package a\n\nfunc Old() int {\n\treturn 1\n}\n",
        "\nfunc Fresh() int {\n\treturn 2\n}\n",
        "Fresh",
    ),
    "A.java": (
        "class Box {\n  int old() {\n    return 1;\n  }\n}\n",
        "class Box {\n  int old() {\n    return 1;\n  }\n\n  /** Doc. */\n  int fresh() {\n    return 2;\n  }\n}\n",
        "Box.fresh",
    ),
    "A.cs": (
        "class Box\n{\n    public int Old()\n    {\n        return 1;\n    }\n}\n",
        (
            "class Box\n{\n    public int Old()\n    {\n        return 1;\n    }\n\n"
            "    public async Task<int> Fresh(int a)\n    {\n        return a;\n    }\n}\n"
        ),
        "Box.Fresh",
    ),
    "a.js": ("function old() {\n  return 1;\n}\n", "\nconst fresh = (a) => {\n  return a;\n};\n", "fresh"),
    "a.ts": (
        "class Box {\n  old(): number {\n    return 1;\n  }\n}\n",
        "class Box {\n  old(): number {\n    return 1;\n  }\n\n  fresh(a: string): string {\n    return a;\n  }\n}\n",
        "Box.fresh",
    ),
    "a.rs": (
        "fn old() -> u8 {\n    1\n}\n",
        "\npub(crate) fn fresh<'a>(a: &'a str) -> &'a str {\n    a\n}\n",
        "fresh",
    ),
    "Dockerfile": (
        "FROM golang:1 AS build\nRUN make\n",
        "\nFROM alpine:3 AS run\nRUN apk add git\n",
        "stage run",
    ),
    "ci.yml": (
        "jobs:\n  test:\n    runs-on: x\n",
        "jobs:\n  test:\n    runs-on: x\n  ship:\n    runs-on: x\n",
        "jobs.ship",
    ),
}


@pytest.mark.parametrize("file", ADDED_FUNCTION)
def test_a_region_takes_the_name_of_the_definition_it_adds(tmp_path, capsys, file):
    before, after, name = ADDED_FUNCTION[file]
    after = before + after if after.startswith("\n") else after
    base, head = commit_pair(tmp_path, {file: before}, {file: after})
    [region] = json.loads(floor("changed", tmp_path, base, head, capsys).out)["regions"]
    assert (region["name"], region["change"]) == (name, "added")


def test_a_change_inside_a_body_is_that_definition_and_outside_it_is_its_lines(tmp_path, capsys):
    body = "".join(f"\tx{n} := {n}\n" for n in range(20))
    before = 'package a\n\nimport "os"\n\n' + "// pad\n" * 12 + "func Work() {\n" + body + "}\n"
    after = before.replace('import "os"', 'import "io"').replace("x15 := 15", "x15 := 0")
    base, head = commit_pair(tmp_path, {"a.go": before}, {"a.go": after})
    regions = json.loads(floor("changed", tmp_path, base, head, capsys).out)["regions"]
    assert [(r["name"], r["change"]) for r in regions] == [("line 3", "changed"), ("Work", "changed")]


def test_an_entry_called_added_for_a_name_the_old_file_has_is_changed(tmp_path):
    before = "package a\n\nfunc Join(a string) string {\n\treturn a\n}\n"
    base, head = commit_pair(tmp_path, {"a.go": before}, {"a.go": before.replace("return a", "return a + a")})
    body = rule(
        "Join (a.go)",
        status="new",
        status_label="Added",
        outcomes=[{"operation": "return", "target": "a", "citation": citation("a.go", head, 4)}],
    )
    report = saved(tmp_path, draft(body), base, head)
    assert report["rules"][0]["status"] == "changed" and report["counts"] == [
        {"label": "Changed", "value": 1}
    ]


# 3. Removed code that is no function, and renamed files


@pytest.mark.parametrize(
    ("file", "before", "after", "name", "said"),
    [
        (
            "a.py",
            "import os\n\ndef f():\n    return 1\n",
            "def f():\n    return 1\n",
            "import os",
            "Code removed.",
        ),
        ("Dockerfile", "FROM a AS one\nRUN x\nFROM b\n", "FROM b\n", "stage one", "Code removed."),
        (
            "a.py",
            "def f():\n    return 1\n\ndef g():\n    return 2\n",
            "def g():\n    return 2\n",
            "f",
            "Function removed.",
        ),
    ],
)
def test_only_a_function_is_a_removed_function(tmp_path, file, before, after, name, said):
    base, head = commit_pair(tmp_path, {file: before}, {file: after})
    # With no "Before" sentence of its own, which the box would say for code that is not a function.
    body = rule(f"{name} ({file})", status="missing", before={})
    assert said in front(saved(tmp_path, draft(body), base, head))


def test_a_renamed_file_says_so(tmp_path, capsys):
    text = "".join(f"RUN step-{n}\n" for n in range(9))
    base, head = commit_pair(tmp_path, {"old.Dockerfile": "FROM a\n" + text}, {"keep.txt": "k\n"})
    git(tmp_path, "mv", "old.Dockerfile", "new.Dockerfile")
    (tmp_path / "new.Dockerfile").write_text("FROM b\n" + text)
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "rename")
    base, head = head, git(tmp_path, "rev-parse", "HEAD")
    regions = json.loads(floor("changed", tmp_path, base, head, capsys).out)["regions"]
    assert {(r["file"], r.get("renamed_from"), r.get("renamed_to")) for r in regions} == {
        ("new.Dockerfile", "old.Dockerfile", None),
        ("old.Dockerfile", None, "new.Dockerfile"),
    }
    rules = [
        rule("FROM b (new.Dockerfile)", status="new", status_label="Added"),
        rule("FROM a (old.Dockerfile)", status="missing", status_label="Removed"),
    ]
    report = saved(tmp_path, draft(*rules), base, head)
    tags = [t.get_text() for t in page_of(report).select("section.entry .tg")]
    assert sorted(tags) == ["Renamed from old.Dockerfile", "Renamed to new.Dockerfile"]
    assert report["counts"] == [{"label": "Renamed", "value": 2}]
    assert "removed" not in front(report).lower()


# 4. A step that runs the same code on both sides

WORK = "def run(n):\n    drop(n)\n    read(n)\n    return n\n"
WORK_AFTER = "def run(n):\n    read(n)\n    drop(n)\n    return n\n"


def steps(commit, *found):
    return [
        {"from": "run", "to": to, "text": text, "citation": citation("m.py", commit, line)}
        for to, text, line in found
    ]


def test_a_moved_call_is_not_gone_and_new_whatever_its_words(tmp_path, capsys):
    base, head = commit_pair(tmp_path, {"m.py": WORK}, {"m.py": WORK_AFTER})
    proposal = draft(rule("run (m.py)"))
    proposal["flow"] = {
        "trigger": "When it runs.",
        "before": steps(base, ("drop", "drop the count before reading", 2), ("read", "read it", 3)),
        "after": steps(head, ("read", "read it", 2), ("drop", "drop the count after reading", 3)),
    }
    assert save(tmp_path, proposal, base, head) in (0, 1)
    said = capsys.readouterr()
    print(said.out, said.err)
    assert "other words" not in said.err
    report = json.loads((run_dir(tmp_path) / "report.json").read_text(encoding="utf-8"))
    marks = [m.get_text() for m in page_of(report).select("section.flow li b, section.flow .fl-mark")]
    assert "Gone" not in " ".join(marks) and "New" not in " ".join(marks)
    assert "Moved" in page_of(report).get_text()


# 5. The footer adds every turn up


def test_the_footer_adds_the_turns_up(tmp_path):
    base, head = commit_pair(tmp_path, {"a.txt": "a\n"}, {"a.txt": "b\n"})
    saved(tmp_path, draft(rule("line 1 (a.txt)")), base, head)
    for tokens, uses, ms in ((100, 21, 9000), (50, 2, 1000), (25, 4, 2000)):
        argv = ["usage", str(run_dir(tmp_path)), "--total-tokens", str(tokens), "--tool-uses", str(uses)]
        assert cli.main([*argv, "--duration-ms", str(ms)]) == 0
    page = (run_dir(tmp_path) / "code-manifest-report.html").read_text(encoding="utf-8")
    assert "Explainer use: 175 tokens, 27 tool calls, 12 s (explainer, 3 turns)" in page


# 6. A missing draft


def test_save_from_a_missing_file_is_one_line_that_names_it(tmp_path, capsys):
    base, head = commit_pair(tmp_path, {"a.txt": "a\n"}, {"a.txt": "b\n"})
    missing = run_dir(tmp_path) / "draft-9.json"
    argv = ["save", str(run_dir(tmp_path)), "--repo", str(tmp_path), "--range", f"{base}..{head}"]
    assert cli.main([*argv, "--from", str(missing)]) == 1
    [line] = capsys.readouterr().err.strip().splitlines()
    assert "draft-9.json" in line


# 7. False alarms of save


def test_a_heading_about_bug_fixes_is_not_a_judgement():
    from code_manifest.words import scan

    assert scan({"summary": "Adds to the Bug Fixes notes a bug fix and bug-fix line."}) == []
    assert scan({"summary": "Removes a bug."})


CALLEE = """def fetch(req):
    if proxy:
        conn = one()
    else:
        conn = two()
    return conn

def send(req):
    conn = fetch(req)
    return conn
"""


@pytest.mark.parametrize(
    ("source", "caller", "to", "lines", "at", "condition"),
    [
        (CALLEE, "send", "fetch", (9, 10), 2, "if proxy:"),
        (
            "def make(t):\n    start()\n    out = build(t)\n    if t.zip:\n        out = pack(out)\n",
            "make",
            "build",
            (2, 5),
            4,
            "if t.zip:",
        ),
    ],
)
def test_no_when_is_asked_for_a_callee_or_a_part_of_a_step(
    tmp_path, capsys, source, caller, to, lines, at, condition
):
    base, head = commit_pair(tmp_path, {"m.py": source}, {"m.py": source + "\n\nX = 1\n"})
    owner = "fetch" if to == "fetch" else "make"
    proposal = draft(
        rule(
            f"{owner} (m.py)",
            decisions=[
                decision(
                    dict(citation("m.py", head, at, owner), end_line=at + 3 if owner == "fetch" else at),
                    condition,
                )
            ],
        )
    )
    step = {"from": caller, "to": to, "text": "do the work", "citation": citation("m.py", head, lines[0])}
    step["citation"]["end_line"] = lines[1]
    proposal["flow"] = {"trigger": "When it runs.", "before": [], "after": [step]}
    save(tmp_path, proposal, base, head)
    assert "has no when" not in capsys.readouterr().err


# 8, 9. No bookkeeping lines; the product's facts before the tests'


def test_the_page_prints_no_line_for_a_name_with_no_conditions():
    report = draft()
    report["flow"] = {"trigger": "t", "before": [], "after": []}
    report["flow_notes"] = {"after": {"missing": [], "unlisted": ["send"]}}
    assert "No conditions are listed" not in render({**report, "rules": []})


def test_the_front_box_is_never_only_a_closed_fold_of_tests():
    write = {"operation": "write", "target": "a file", "citation": citation("tests/x.py", "a" * 40, 1)}
    body = rule("test_x (tests/x.py)", outcomes=[write])
    body["id"] = "r1"
    box = page_of(draft(body)).select_one(".gold")
    assert box.select_one("details") is None and box.select_one("ul")


# 10, 11. The prompt and the version


def test_the_explainer_is_asked_what_happened_before():
    from test_install import PLUGIN

    text = " ".join(
        (PLUGIN / "code_manifest" / "prompt_templates" / "explainer.md").read_text(encoding="utf-8").split()
    )
    assert "failed, was slow or was refused" in text


def test_the_package_takes_the_plugins_number():
    from test_install import PLUGIN, ROOT

    number = json.loads((PLUGIN / "kimi.plugin.json").read_text(encoding="utf-8"))["version"]
    assert f'\nversion = "{number}"\n' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert number == "0.4.23"


# 7, from the last three runs. A place where the change only inserts, and a run whose program is not written


def test_an_old_line_can_be_cited_where_the_change_only_inserts(tmp_path, capsys):
    before = "function arm(d) {\n  setTimeout(stop, d);\n}\n"
    after = before.replace("  setTimeout", "  if (!fits(d)) return;\n  setTimeout")
    base, head = commit_pair(tmp_path, {"a.js": before}, {"a.js": after})
    was = {"operation": "start", "target": "a timer", "citation": citation("a.js", base, 2)}
    body = rule("arm (a.js)", before={"explanation": {"text": "Did it."}, "outcomes": [was]})
    assert save(tmp_path, draft(body), base, head) == 0
    assert "not in or near" not in capsys.readouterr().err


@pytest.mark.parametrize(
    ("line", "target", "warned"),
    [
        ("    setTimeout(stop, delay)\n", "a timer", False),
        ('    cmd.args(["-z", word])\n', "rg on a gzip file", False),
        ("    subprocess.run([program, name])\n", "gzip or bzip2", False),
        ('    subprocess.run(["git", "cat-file", name])\n', "the changed file", True),
    ],
)
def test_the_program_warning_needs_a_program_written_in_the_lines(tmp_path, capsys, line, target, warned):
    base, head = commit_pair(tmp_path, {"m.py": "def f():\n    pass\n"}, {"m.py": "def f():\n" + line})
    done = {"operation": "run", "target": target, "citation": citation("m.py", head, 2, "f")}
    save(tmp_path, draft(rule("f (m.py)", outcomes=[done])), base, head)
    assert ("uses no word of the cited lines" in capsys.readouterr().err) is warned


# Code moved into another function


MOVED_BEFORE = """def dispatch(a):
    if a.cmd == "launch":
        start_run(a.repo, a.again)
        print(launch_prompt(a.repo, a.range), end="")
    elif a.cmd == "read":
        if not is_folder(a.repo):
            return 1
"""
MOVED_AFTER = """def dispatch(a):
    if a.cmd == "launch":
        return launch(a)
    elif a.cmd == "read":
        if not is_folder(a.repo):
            return 1

def launch(a):
    start_run(a.repo, a.again)
    print(launch_prompt(a.repo, a.range), end="")
"""


def moved_report(tmp_path):
    base, head = commit_pair(tmp_path, {"m.py": MOVED_BEFORE}, {"m.py": MOVED_AFTER})

    def printed(commit, line, name):
        return {
            "operation": "write",
            "target": "the prompt",
            "citation": citation("m.py", commit, line, name),
        }

    gone = rule(
        "dispatch (m.py)",
        before={"explanation": {"text": "Printed."}, "outcomes": [printed(base, 4, "dispatch")]},
    )
    added = rule("launch (m.py)", status="new", outcomes=[printed(head, 10, "launch")])
    proposal = draft(gone, added)
    proposal["flow"] = {
        "trigger": "When launch runs.",
        "before": [
            {
                "from": "dispatch",
                "to": "start_run",
                "text": "move the run aside",
                "citation": citation("m.py", base, 3),
            }
        ],
        "after": [
            {
                "from": "launch",
                "to": "start_run",
                "text": "move the run aside",
                "citation": citation("m.py", head, 9),
            }
        ],
    }
    proposal["rules"][0]["decisions"] = []
    proposal["rules"][0]["before"]["decisions"] = []
    return base, head, saved(tmp_path, proposal, base, head)


def test_code_moved_into_another_function_is_not_gone_and_new(tmp_path):
    _, _, report = moved_report(tmp_path)
    page = page_of(report)
    rows = " ".join(li.get_text(" ", strip=True) for li in page.select("section.entry .rows > li"))
    assert "Moved to launch" in rows and "Moved from dispatch" in rows and "Gone" not in rows
    assert "the prompt" not in front(report)
    marks = [m.get_text(strip=True) for m in page.select("section.flow ol .rk2")]
    assert marks == ["Moved to launch", "Moved from dispatch"]


def test_a_condition_of_another_branch_is_not_listed_for_the_steps(tmp_path):
    base, head = commit_pair(tmp_path, {"m.py": MOVED_BEFORE}, {"m.py": MOVED_BEFORE + "\nX = 1\n"})
    other = decision(citation("m.py", base, 6, "dispatch"), "if not is_folder(a.repo):")
    body = rule("dispatch (m.py)", before={"explanation": {"text": "Did."}, "decisions": [other]})
    proposal = draft(body)
    step = {
        "from": "dispatch",
        "to": "start_run",
        "text": "move the run aside",
        "citation": citation("m.py", base, 3),
    }
    proposal["flow"] = {"trigger": "When launch runs.", "before": [step], "after": []}
    report = saved(tmp_path, proposal, base, head)
    assert "is_folder" not in json.dumps(report.get("flow_notes", {}))


def test_a_line_that_only_gained_a_comma_is_not_gone(tmp_path):
    before = '{\n  "dropped": "The diagram was left out."\n}\n'
    after = '{\n  "dropped": "The diagram was left out.",\n  "more": "x"\n}\n'
    base, head = commit_pair(tmp_path, {"m.json": before}, {"m.json": after})
    was = {"operation": "show", "target": "the message", "citation": citation("m.json", base, 2)}
    body = rule("line 2 (m.json)", before={"explanation": {"text": "Had it."}, "outcomes": [was]})
    body["outcomes"] = [{"operation": "add", "target": "a message", "citation": citation("m.json", head, 3)}]
    report = saved(tmp_path, draft(body), base, head)
    assert "Gone" not in [chip for chip, _ in chips(report)]


# Large changes fold what a reader rarely opens


def test_a_large_change_folds_tests_fixtures_and_version_numbers(tmp_path):
    number = '{\n  "version": "1.2.3"\n}\n'
    files = {"a.py": "def f():\n    return 1\n", "tests/test_a.py": "def test_f():\n    return 1\n"}
    files |= {"tests/fixtures/x.json": '{\n  "a": 1\n}\n', "plugin.json": number}
    after = {name: text.replace("1", "2") for name, text in files.items()} | {
        "plugin.json": number.replace("3", "4")
    }
    base, head = commit_pair(tmp_path, files, after)
    names = ["f (a.py)", "test_f (tests/test_a.py)", "line 2 (tests/fixtures/x.json)", "line 2 (plugin.json)"]
    rules = [rule(name) for name in names] + [rule(f"g{n} (a.py)") for n in range(40)]
    report = saved(tmp_path, draft(*rules), base, head)
    folds = [d.get_text(" ", strip=True) for d in page_of(report).select("details.fold summary")]
    assert sorted(set(folds)) == ["Folded 1 fixture entry", "Folded 1 test entry", "Folded 1 version number"]


def test_outcomes_about_much_the_same_thing_are_one_changed_row(tmp_path):
    before = "def f(d):\n    idle(d)\n"
    after = "def f(d):\n    if fits(d):\n        idle(d)\n        stage(d)\n"
    base, head = commit_pair(tmp_path, {"m.py": before}, {"m.py": after})

    def done(target, commit, line):
        return {"operation": "set", "target": target, "citation": citation("m.py", commit, line, "f")}

    body = rule(
        "f (m.py)",
        outcomes=[done("the idle timer for a fitting limit only", head, 3), done("a stage clock", head, 4)],
        before={
            "explanation": {"text": "Did."},
            "outcomes": [done("the idle timer with any limit", base, 2)],
        },
    )
    found = [chip for chip, _ in chips(saved(tmp_path, draft(body), base, head))]
    assert sorted(found) == ["Changed", "New"]


def test_no_hint_when_the_conditions_of_the_same_lines_differ(tmp_path, capsys):
    base, head = commit_pair(tmp_path, {"m.py": WORK}, {"m.py": WORK + "\nX = 1\n"})
    proposal = draft(rule("run (m.py)"))
    after = steps(head, ("drop", "drop the count", 2))
    after[0]["when"] = "the count fits"
    proposal["flow"] = {"trigger": "t", "before": steps(base, ("drop", "drop the count", 2)), "after": after}
    save(tmp_path, proposal, base, head)
    assert "in other words" not in capsys.readouterr().err


def test_a_step_said_the_same_but_citing_other_code_has_not_moved():
    from code_manifest.flow import marks

    old = [{"from": "dispatch", "to": "start_run", "text": "move the run aside"}]
    new = [{"from": "launch", "to": "start_run", "text": "move the run aside"}]
    assert marks(old, new, ([("start_run", "(", "a")], [("start_run", "(", "key")])) == (["Gone"], ["New"])


# From review: what a guarded call and a tightened check must say


GUARD_BEFORE = "def arm(d):\n    wait(d)\n    if d.socket:\n        idle(d)\n"
GUARD_AFTER = (
    "def arm(d):\n    if fits(d):\n        wait(d)\n    if d.socket and fits(d.socket):\n        idle(d)\n"
)


def guarded(tmp_path, before_outcomes, after_outcomes, conditions=True):
    base, head = commit_pair(tmp_path, {"m.py": GUARD_BEFORE}, {"m.py": GUARD_AFTER})

    def done(commit, found):
        op, target, line = found
        return {"operation": op, "target": target, "citation": citation("m.py", commit, line, "arm")}

    old = [decision(citation("m.py", base, 3, "arm"), "if d.socket:")] if conditions else []
    new = (
        [decision(citation("m.py", head, 4, "arm"), "if d.socket and fits(d.socket):")] if conditions else []
    )
    body = rule(
        "arm (m.py)",
        decisions=new,
        outcomes=[done(head, f) for f in after_outcomes],
        before={
            "explanation": {"text": "Did."},
            "decisions": old,
            "outcomes": [done(base, f) for f in before_outcomes],
        },
    )
    return saved(tmp_path, draft(body), base, head)


def test_a_call_that_is_now_guarded_stays_new(tmp_path):
    report = guarded(tmp_path, [], [("start", "a stage clock for a fitting delay only", 3)])
    assert ("New", "start a stage clock for a fitting delay only") in [
        (c, t[4:].split(" m.py")[0]) for c, t in chips(report)
    ]


def test_a_call_already_there_says_so_when_nothing_on_the_way_changed(tmp_path):
    report = guarded(tmp_path, [("read", "the socket flag", 3)], [("run", "the wait", 3)], conditions=False)
    assert "Already there before" in [chip for chip, _ in chips(report)]


def test_two_outcomes_that_cite_the_same_code_are_one_changed_row(tmp_path):
    report = guarded(
        tmp_path, [("start", "a clock every time", 2)], [("set", "an alarm for fitting delays", 3)]
    )
    found = [chip for chip, _ in chips(report)]
    assert found == ["Changed", "Changed"]


def test_a_tightened_check_of_the_product_is_in_the_front_box(tmp_path):
    assert "This check changed: was d.socket , now also needs fits(d.socket)" in front(
        guarded(tmp_path, [], [])
    )


def test_a_removed_line_is_said_as_far_as_it_is_known(tmp_path):
    base, head = commit_pair(
        tmp_path,
        {"m.py": "def f(t):\n    if len(t) < 8:\n        return 1\n"},
        {"m.py": "def f(t):\n    return short(t)\n"},
    )
    old = decision(citation("m.py", base, 2, "f"), "if len(t) < 8:")
    report = saved(tmp_path, draft(entry("f", "m.py", [old])), base, head)
    assert "This line is no longer in the file: if len(t) < 8:" in front(report)


def test_no_hint_is_given_for_a_when_that_differs_with_the_same_words(tmp_path, capsys):
    base, head = commit_pair(tmp_path, {"m.py": WORK}, {"m.py": WORK + "\nX = 1\n"})
    proposal = draft(rule("run (m.py)"))
    after = steps(head, ("drop", "drop the count", 2))
    after[0]["when"] = "the count fits"
    before = steps(base, ("drop", "drop the count", 2))
    before[0]["when"] = "the count is set"
    proposal["flow"] = {"trigger": "t", "before": before, "after": after}
    save(tmp_path, proposal, base, head)
    assert "in other words" not in capsys.readouterr().err


def test_a_moved_step_names_where_it_went(tmp_path):
    _, _, report = moved_report(tmp_path)
    marks = [m.get_text(strip=True) for m in page_of(report).select("section.flow ol .rk2")]
    assert marks == ["Moved to launch", "Moved from dispatch"]


def test_a_line_that_only_gained_a_semicolon_or_bracket_is_the_same_line():
    from code_manifest.pairing import code_lines

    assert code_lines("send(a, b)\n", loose=True) == code_lines("send(a, b);\n", loose=True)
    assert code_lines('"k": "v"\n', loose=True) == code_lines('"k": "v"},\n', loose=True)


def test_a_line_inside_a_larger_citation_is_not_the_same_code():
    from code_manifest.render import compare_outcomes

    old = {"operation": "show", "target": "the left-out note", "citation": citation("m.json", "a" * 40, 4)}
    old["found"] = citation("m.json", "b" * 40, 4)
    new = {
        "operation": "add",
        "target": "two folder texts",
        "citation": dict(citation("m.json", "b" * 40, 4), end_line=9),
    }
    assert compare_outcomes([old], [new])[1] == []


def test_a_listed_line_the_new_file_holds_is_not_gone(tmp_path):
    before = '{\n  "refused": "No folder.",\n  "left_out": "The note was left out."\n}\n'
    after = '{\n  "refused": "No folder, or give two.",\n  "left_out": "The note was left out.",\n  "one": "x"\n}\n'
    base, head = commit_pair(tmp_path, {"m.json": before}, {"m.json": after})

    def shown(commit, target, lo, hi):
        return {
            "operation": "show",
            "target": target,
            "citation": dict(citation("m.json", commit, lo), end_line=hi),
        }

    was = [shown(base, "the refusal text", 2, 2), shown(base, "the left-out note", 3, 3)]
    new = [shown(head, "the refusal with a second way", 2, 2), shown(head, "two folder texts", 3, 4)]
    body = rule("line 2 (m.json)", outcomes=new, before={"explanation": {"text": "Had it."}, "outcomes": was})
    found = [chip for chip, _ in chips(saved(tmp_path, draft(body), base, head))]
    assert "Still there" in found and "Gone" not in found
