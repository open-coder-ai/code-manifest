"""Tests for the floor commands and the plugin files."""

import json
import os
import re
import subprocess
from pathlib import Path

import jsonschema
import pytest

from code_manifest import cli
from code_manifest.cite import check_report
from code_manifest.ids import assign_ids
from code_manifest.impact import (
    changed_functions,
    changed_lines,
    split_range,
    uncovered,
    unparsed_warnings,
)
from code_manifest.render import fill
from code_manifest.render import render as render_page
from code_manifest.words import scan

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "code-manifest"
SCHEMA = json.loads((PLUGIN / "code_manifest" / "report_schema.json").read_text(encoding="utf-8"))
BEFORE = "def guard(user):\n    if not user.is_authenticated:\n        return redirect('/login')\n    return user\n"
AFTER = (
    "def guard(user):\n    if user.is_anonymous:\n        return redirect('/login')\n    return user\n\n\n"
    "def audit(user):\n    log.write(user)\n"
)


def git(repo, *args):
    """Run git in a test repository and return its output."""
    cmd = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """A git repository with BEFORE committed, then AFTER committed; returns (path, base, head)."""
    git(tmp_path, "init", "-q")
    (tmp_path / "m.py").write_text(BEFORE)
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "base")
    base = git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "m.py").write_text(AFTER)
    git(tmp_path, "commit", "-q", "-am", "head")
    return tmp_path, base, git(tmp_path, "rev-parse", "HEAD")


def cite(fn, lo, hi, commit):
    """A citation of m.py."""
    return {"file": "m.py", "function": fn, "start_line": lo, "end_line": hi, "commit": commit}


def guard_rule(base, head):
    """The explanation of guard: now and before, citing the real lines."""
    return {
        "title": "guard",
        "status": "changed",
        "entry_point": "guard (m.py)",
        "explanation": {"text": "Sends a visitor flagged anonymous to the login page."},
        "decisions": [
            {"mode": "none", "condition": "user.is_anonymous", "citation": cite("guard", 2, 3, head)}
        ],
        "outcomes": [
            {"operation": "return", "target": "redirect('/login')", "citation": cite("guard", 3, 3, head)}
        ],
        "before": {
            "explanation": {"text": "Sent a visitor who is not authenticated to the login page."},
            "decisions": [
                {
                    "mode": "none",
                    "condition": "if not user.is_authenticated:",
                    "citation": cite("guard", 2, 3, base),
                }
            ],
            "outcomes": [
                {"operation": "return", "target": "redirect('/login')", "citation": cite("guard", 3, 3, base)}
            ],
        },
    }


def audit_rule(head):
    """The explanation of the added function audit."""
    return {
        "title": "audit",
        "status": "new",
        "status_label": "Added",
        "entry_point": "audit (m.py)",
        "explanation": {"text": "Writes the user to the log."},
        "outcomes": [
            {"operation": "write", "target": "log.write(user)", "citation": cite("audit", 8, 8, head)}
        ],
    }


def make_draft(*rules):
    """A draft report, without ids."""
    return {
        "schema_version": "1",
        "kind": "explain",
        "project": "demo",
        "summary": "guard now tests user.is_anonymous, and audit logs the user.",
        "sections": [{"type": "functions", "heading": "Changed functions"}],
        "rules": list(rules),
    }


def run_dir(path):
    """The one folder save may write."""
    return path / ".code-manifest" / "run"


def write_draft(path, draft, name="draft-1.json"):
    """Write a draft file into the run folder and return its path."""
    run_dir(path).mkdir(parents=True, exist_ok=True)
    out = run_dir(path) / name
    out.write_text(json.dumps(draft))
    return out


def save(path, draft, base, head, extra=()):
    """Run the save command on a draft."""
    draft_file = write_draft(path, draft)
    argv = [
        "save",
        str(run_dir(path)),
        "--repo",
        str(path),
        "--range",
        base + ".." + head,
        "--from",
        str(draft_file),
    ]
    return cli.main(argv + list(extra))


def test_changed_functions_and_lines(repo):
    """The range's changed, added and removed functions; the changed line ranges of both sides."""
    path, base, head = repo
    found = {f["name"]: f["change"] for f in changed_functions(str(path), base + ".." + head)}
    assert found == {"guard": "changed", "audit": "added"}
    (path / "m.py").write_text(AFTER.split("\n\n\ndef audit")[0] + "\n")
    git(path, "commit", "-qam", "drop")
    removed = {f["name"]: f["change"] for f in changed_functions(str(path), head + "..HEAD")}
    assert removed == {"audit": "removed"}
    assert "old" in changed_lines(str(path), base, head)["m.py"]
    assert (
        split_range("a..b") == ("a", "b")
        and split_range("a") is None
        and changed_functions(str(path), "HEAD") == []
    )


def test_lines_only_gained_or_lost_do_not_make_a_function_added_or_removed(tmp_path):
    """A function that stands on both sides is changed, whichever side alone holds the changed lines."""
    git(tmp_path, "init", "-q")
    (tmp_path / "m.py").write_text(
        "def grows(a):\n    return a\n\n\ndef shrinks(b):\n    print(b)\n    return b\n"
        "\n\ndef goes():\n    return 1\n"
    )
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "a")
    first = git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "m.py").write_text(
        "def grows(a):\n    a += 1\n    return a\n\n\ndef shrinks(b):\n    return b\n"
        "\n\ndef comes():\n    return 2\n"
    )
    git(tmp_path, "commit", "-qam", "b")
    found = {f["name"]: f for f in changed_functions(str(tmp_path), first + "..HEAD")}
    assert {n: f["change"] for n, f in found.items()} == {
        "grows": "changed",
        "shrinks": "changed",
        "goes": "removed",
        "comes": "added",
    }
    assert (found["grows"]["base"], found["grows"]["head"]) == (1, 1)
    assert (found["shrinks"]["base"], found["shrinks"]["head"]) == (5, 6)


def test_nested_function_changes_are_listed(tmp_path):
    """A change inside a nested function lists both the nested and the enclosing function."""
    git(tmp_path, "init", "-q")
    (tmp_path / "m.py").write_text(
        "def outer(f):\n    def inner(x):\n        return f(x)\n    return inner\n"
    )
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "a")
    first = git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "m.py").write_text(
        "def outer(f):\n    def inner(x):\n        return f(x) + 1\n    return inner\n"
    )
    git(tmp_path, "commit", "-qam", "b")
    names = {f["name"] for f in changed_functions(str(tmp_path), first + "..HEAD")}
    assert names == {"outer", "outer.inner"}


def test_changed_prints_the_commits_and_functions(repo, capsys):
    """The changed command prints base, head and the functions; diff and source print the code."""
    path, base, head = repo
    assert cli.main(["changed", str(path), base + ".." + head]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["base"] == base and out["head"] == head and len(out["functions"]) == 2
    assert cli.main(["diff", str(path), base + ".." + head]) == 0
    assert "+    if user.is_anonymous:" in capsys.readouterr().out
    assert cli.main(["source", str(path), base, "m.py"]) == 0
    assert "2\t    if not user.is_authenticated:" in capsys.readouterr().out


def test_scan_finds_judgement_words_and_leaves_quoted_code_alone():
    """Prose with a judgement word fails; the same word in a quoted condition does not."""
    bad = {"rules": [{"explanation": {"text": "This is a vulnerable redirect."}}]}
    assert any("vulnerable" in p for p in scan(bad))
    ok = {"rules": [{"decisions": [{"condition": "user.is_safe", "citation": {"function": "unsafe_name"}}]}]}
    assert scan(ok) == []
    plain = {"summary": "Builds the query by joining the request's name into the SQL text, then runs it."}
    assert scan(plain) == []


def test_every_judgement_word_in_the_list_is_caught():
    """No word of the list slips through the scan, in any letter case."""
    words = json.loads((PLUGIN / "code_manifest" / "data" / "floor.json").read_text(encoding="utf-8"))[
        "judgement_words"
    ]
    for w in words:
        assert scan({"explanation": {"text": "It is " + w.upper() + " here."}}), w


def test_citation_check_holds_and_breaks(repo):
    """Right lines pass; a wrong quote, range or file is reported."""
    path, base, head = repo
    full = (git(path, "rev-parse", base), git(path, "rev-parse", head))
    report = {"rules": [guard_rule(base, head), audit_rule(head)]}
    assert check_report(report, str(path), *full) == []
    wrong = guard_rule(base, head)
    wrong["decisions"][0]["condition"] = "user.is_staff"
    assert any("not in" in p for p in check_report({"rules": [wrong]}, str(path), *full))
    far = guard_rule(base, head)
    far["outcomes"][0]["citation"].update(start_line=90, end_line=90)
    assert any("outside" in p for p in check_report({"rules": [far]}, str(path), *full))
    gone = guard_rule(base, head)
    gone["outcomes"][0]["citation"]["file"] = "nope.py"
    assert any("cannot read" in p for p in check_report({"rules": [gone]}, str(path), *full))


def test_citation_must_sit_inside_the_function_it_names(repo):
    """Lines of a neighbouring function are refused, even when they are real lines of the same file."""
    path, base, head = repo
    full = (git(path, "rev-parse", base), git(path, "rev-parse", head))
    # AFTER: guard is lines 1-4, audit is lines 7-8. Lines 7-8 cite guard: wrong function.
    into_audit = guard_rule(base, head)
    into_audit["outcomes"][0]["citation"].update(start_line=7, end_line=8)
    problems = check_report({"rules": [into_audit]}, str(path), *full)
    assert any("not inside the function guard" in p and "outcomes[0]" in p for p in problems)
    # The same lines named for their own function pass.
    right = guard_rule(base, head)
    right["outcomes"][0]["citation"].update(start_line=7, end_line=8, function="audit")
    assert check_report({"rules": [right]}, str(path), *full) == []
    # A decision that straddles the end of guard is also refused.
    straddle = guard_rule(base, head)
    straddle["decisions"][0]["citation"].update(start_line=4, end_line=7)
    assert any(
        "not inside the function guard" in p for p in check_report({"rules": [straddle]}, str(path), *full)
    )


def test_every_citation_must_name_the_right_commit(repo):
    """A before-citation must cite the base commit, an after-citation the head commit; no commit is refused."""
    path, base, head = repo
    full = (git(path, "rev-parse", base), git(path, "rev-parse", head))
    short = guard_rule(base[:10], head[:10])
    assert check_report({"rules": [short]}, str(path), *full) == []
    at_head = guard_rule(base, head)
    at_head["before"]["decisions"][0]["citation"]["commit"] = head
    problems = check_report({"rules": [at_head]}, str(path), *full)
    assert any("before.decisions[0]" in p and "must cite the base commit" in p for p in problems)
    at_base = guard_rule(base, head)
    at_base["decisions"][0]["citation"]["commit"] = base
    assert any("must cite the head commit" in p for p in check_report({"rules": [at_base]}, str(path), *full))
    missing = guard_rule(base, head)
    del missing["outcomes"][0]["citation"]["commit"]
    assert any("cites commit none" in p for p in check_report({"rules": [missing]}, str(path), *full))
    unknown = guard_rule(base, head)
    unknown["outcomes"][0]["citation"]["commit"] = "deadbeef"
    assert any("must cite the head commit" in p for p in check_report({"rules": [unknown]}, str(path), *full))
    with_schema = make_draft(missing)
    assert any(
        "commit" in e.message for e in jsonschema.Draft202012Validator(SCHEMA).iter_errors(with_schema)
    )


def test_ids_come_from_the_cited_function(repo):
    """The id follows the cited file and function; a repeat of the same function gets a counter."""
    _, base, head = repo
    a, b = assign_ids(make_draft(guard_rule(base, head), guard_rule(base, head)))["rules"]
    assert re.fullmatch(r"[0-9a-f]{12}", a["id"]) and b["id"] == a["id"] + "-2"
    other = assign_ids(make_draft(audit_rule(head)))["rules"][0]
    assert other["id"] != a["id"]


def test_uncovered_flags_a_changed_function_no_rule_names(repo):
    """A changed function that no rule mentions is reported."""
    path, base, head = repo
    changed = changed_functions(str(path), base + ".." + head)
    assert uncovered(make_draft(guard_rule(base, head), audit_rule(head)), changed) == []
    warnings = uncovered(make_draft(guard_rule(base, head)), changed)
    assert len(warnings) == 1 and "audit" in warnings[0]


def test_save_writes_a_valid_report_that_renders_without_a_verdict(repo, capsys):
    """Save checks and writes report.json; show renders a page with a summary line and no verdict tag."""
    path, base, head = repo
    assert save(path, make_draft(guard_rule(base, head), audit_rule(head)), base, head) == 0
    report = json.loads((run_dir(path) / "report.json").read_text(encoding="utf-8"))
    jsonschema.validate(report, SCHEMA)
    assert [c["label"] for c in report["counts"]] == ["Changed", "Added"] and report["run"]["head"] == head
    assert (
        report["sections"][0]["type"] == "functions"
        and "verdict" not in report
        and all(re.fullmatch(r"[0-9a-f]{12}", r["id"]) for r in report["rules"])
    )
    assert cli.main(["show", str(run_dir(path))]) == 0
    html = (run_dir(path) / "code-manifest-report.html").read_text(encoding="utf-8")
    assert "guard now tests user.is_anonymous" in html and "vtag" not in html and "Added" in html
    assert render_page(report) == html
    assert "functions explained" in capsys.readouterr().out


def test_save_overwrites_the_draft_run_block_from_git(repo):
    """A draft that names a different base, head and id is saved with the real range from git."""
    path, base, head = repo
    draft = make_draft(guard_rule(base, head), audit_rule(head))
    draft["run"] = {
        "id": "0000000..1111111",
        "base": "0" * 40,
        "head": "1" * 40,
    }
    assert save(path, draft, base, head) == 0
    report = json.loads((run_dir(path) / "report.json").read_text(encoding="utf-8"))
    assert report["run"]["id"] == base[:7] + ".." + head[:7]
    assert report["run"]["base"] == base
    assert report["run"]["head"] == head


def test_save_warns_about_a_skipped_function_but_saves(repo, capsys):
    """A changed function with no rule is a warning, not a refusal."""
    path, base, head = repo
    assert save(path, make_draft(guard_rule(base, head)), base, head) == 0
    assert "audit" in capsys.readouterr().err


def test_save_refuses_judgement_a_bad_citation_and_bad_schema(repo, capsys):
    """A failing check writes nothing and says why."""
    path, base, head = repo
    judged = guard_rule(base, head)
    judged["explanation"]["text"] = "This is risky."
    assert save(path, make_draft(judged), base, head) == 1
    wrong = guard_rule(base, head)
    wrong["decisions"][0]["citation"].update(start_line=1, end_line=1)
    assert save(path, make_draft(wrong), base, head) == 1
    broken = guard_rule(base, head)
    del broken["explanation"]
    assert save(path, make_draft(broken), base, head) == 1
    err = capsys.readouterr().err
    assert "risky" in err and "not in" in err and "explanation" in err
    assert not (run_dir(path) / "report.json").exists()


def test_save_writes_only_inside_the_run_folder(repo, tmp_path_factory):
    """Any other folder, a parent and a symlinked .code-manifest are refused."""
    path, base, head = repo
    RANGE = base + ".." + head
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    draft = write_draft(path, make_draft(guard_rule(base, head)))
    for bad in (elsewhere, path / ".code-manifest", path / ".code-manifest" / "other", path / "run"):
        argv = ["save", str(bad), "--repo", str(path), "--range", RANGE, "--from", str(draft)]
        assert cli.main(argv) == 1 and not (bad / "report.json").exists()
    (path / ".code-manifest" / "run" / "draft-1.json").rename(path / "draft-keep.json")
    (path / ".code-manifest" / "run").rmdir()
    (path / ".code-manifest").rmdir()
    (path / ".code-manifest").symlink_to(elsewhere)
    argv = [
        "save",
        str(run_dir(path)),
        "--repo",
        str(path),
        "--range",
        RANGE,
        "--from",
        str(path / "draft-keep.json"),
    ]
    assert cli.main(argv) == 1 and not (elsewhere / "run").exists()


def test_save_reads_a_draft_only_from_the_run_folder(repo, tmp_path_factory):
    """A draft-*.json in the run folder is read; any other place or name is refused, symlinks included."""
    path, base, head = repo
    RANGE = base + ".." + head
    run = run_dir(path)
    good = write_draft(path, make_draft(guard_rule(base, head)))
    outside = tmp_path_factory.mktemp("d") / "draft-2.json"
    outside.write_text(good.read_text(encoding="utf-8"), encoding="utf-8")
    link = run / "draft-3.json"
    link.symlink_to(outside)
    other = write_draft(path, make_draft(guard_rule(base, head)), "notes.json")
    sub = run / "sub"
    sub.mkdir()
    (sub / "draft-4.json").write_text(good.read_text(encoding="utf-8"), encoding="utf-8")
    for bad in (outside, link, other, sub / "draft-4.json", path / "draft-5.json", run / "report.json"):
        argv = ["save", str(run), "--repo", str(path), "--range", RANGE, "--from", str(bad)]
        assert cli.main(argv) == 1, bad
    assert not (run / "report.json").exists()
    assert cli.main(["save", str(run), "--repo", str(path), "--range", RANGE, "--from", str(good)]) == 0


def launch(path, range_):
    """Run the launch command and return its exit code."""
    return cli.main(["launch", "--repo", str(path), "--range", range_, "--print"])


def test_launch_refuses_bad_inputs_and_prints_only_the_two_inputs(repo, tmp_path_factory, capsys):
    """A non-git repo, a range that does not resolve or is a single revision are refused; the prompt is fixed text."""
    path, base, head = repo
    plain = tmp_path_factory.mktemp("plain")
    assert launch(path, base + ".." + head) == 0
    out = capsys.readouterr().out
    assert out == fill("explainer_launch.txt", repo=str(path), range=base + ".." + head)
    assert launch(plain, "a..b") == 1 and launch(path / "nope", "a..b") == 1
    for bad in ("HEAD", "", "nosuch..HEAD", base + "..nosuch"):
        assert launch(path, bad) == 1, bad
    assert "git repository" in capsys.readouterr().err
    template = (PLUGIN / "code_manifest" / "templates" / "explainer_launch.txt").read_text(encoding="utf-8")
    assert set(re.findall(r"__([A-Z]+)__", template)) == {t.upper() for t in cli.LAUNCH_INPUTS}
    one, two = cli.launch_prompt("AAA", "BBB"), cli.launch_prompt("xx", "yyyy")
    assert one.replace("AAA", "").replace("BBB", "") == two.replace("xx", "").replace("yyyy", "")
    with pytest.raises(SystemExit):
        cli.main(["launch", "--repo", "r", "--range", "a..b", "--task", "t"])
    with pytest.raises(SystemExit):
        cli.main(["launch", "--repo", "r"])


def test_schema_command_prints_the_schema_and_docs(capsys):
    """`schema` prints the schema and its docs."""
    assert cli.main(["schema"]) == 0
    out = capsys.readouterr().out
    assert '"schema_version"' in out and "# report.json" in out


def test_skill_stops_when_the_repo_path_is_missing_or_not_git():
    """The skill stops and asks for the right path; it never picks another checkout."""
    skill = (PLUGIN / "skills" / "code-manifest" / "SKILL.md").read_text(encoding="utf-8")
    assert "does not exist, or is not a git repository" in skill
    assert "stop and ask the person" in skill and "for the right path" in skill
    assert "Never choose another checkout yourself, even one that looks like the same repository" in skill


def test_skill_and_agent_files():
    """The skill passes two inputs; the explainer has read tools, a scoped Write and the floor; no verdict."""
    skill = (PLUGIN / "skills" / "code-manifest" / "SKILL.md").read_text(encoding="utf-8")
    assert skill.startswith("---\nname: code-manifest\n")
    assert "never by this session" in skill and 'code-manifest launch --repo REPO --range "RANGE"' in skill
    assert "Never write or edit a\n  draft or a report yourself" in skill
    for gone in ("baseline", "slot", "combine", "Hold", "Block"):
        assert gone not in skill and gone not in (PLUGIN / "agents" / "explainer.md").read_text(
            encoding="utf-8"
        ), gone
    agent = (PLUGIN / "agents" / "explainer.md").read_text(encoding="utf-8")
    head = agent.split("---")[1]
    tools = [t.strip() for t in re.search(r"^tools: (.*)$", head, re.MULTILINE).group(1).split(",")]
    assert tools == [
        "Read",
        "Grep",
        "Glob",
        "Write(.code-manifest/run/draft-*.json)",
        "Bash(code-manifest:*)",
    ]
    assert "model:" not in head
    for needed in (
        'code-manifest changed REPO "RANGE"',
        "code-manifest schema",
        "--from",
        "best effort",
        "Explain, never judge",
    ):
        assert needed in agent, needed


def test_readme_leads_with_the_explanation_and_states_the_limits():
    """The README opens with what the change does and says what it does not promise."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    lines = readme.split("\n")
    cover, title, opening = [line for line in lines if line][:3]
    assert cover.startswith("<img ") and title == "# Code manifest"
    assert opening.startswith("**What this change does, in plain English.**")
    # Without a blank line after it, GitHub reads the title below a line of HTML as HTML.
    assert lines[1] == ""
    assert "## What it does not promise" in readme and "gives no verdict" in readme
    assert (
        "does not claim to catch every change" in readme and "convention the plugin cannot enforce" in readme
    )


def test_plugin_manifests():
    """The plugin and marketplace manifests name the plugin and point at this folder."""
    plugin = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    assert plugin["name"] == "code-manifest"
    assert (
        market["plugins"][0]["name"] == plugin["name"]
        and market["plugins"][0]["source"] == "./plugins/code-manifest"
    )
    launcher = PLUGIN / "bin" / "code-manifest"
    # Windows has no executable bit, so the committed mode is the check wherever git can report it.
    staged = subprocess.run(
        ["git", "ls-files", "-s", "--", launcher.relative_to(ROOT).as_posix()],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if staged.returncode == 0 and staged.stdout:
        assert staged.stdout.startswith("100755"), "the launcher must be committed executable"
    elif os.name != "nt":
        assert launcher.stat().st_mode & 0o111


def test_no_model_name_in_the_plugin_files():
    """No model name appears in any committed plugin or package file."""
    banned = re.compile(r"haiku|sonnet|opus|fable|claude-[a-z0-9]", re.IGNORECASE)
    folders = ["plugins", ".claude-plugin", "bench", "tests"]
    kinds = {".py", ".json", ".md", ".txt", ".html", ""}
    paths = [p for f in folders for p in (ROOT / f).rglob("*") if p.is_file() and p.suffix in kinds]
    for path in paths:
        if "__pycache__" not in str(path) and path.name != "test_floor.py":
            assert not banned.search(path.read_text(errors="ignore")), path


def test_the_removed_machinery_is_gone():
    """No approvals, baselines, Hold/Block, consistency voting or hash-signing code remains in the floor."""
    code = " ".join(
        p.read_text(encoding="utf-8")
        for p in (PLUGIN / "code_manifest").glob("*.py")
        if p.name != "render.py"
    )
    for gone in ("apply_baseline", "combine", "sha256", "baseline", "unsure", "egress"):
        assert gone not in code, gone
    assert not (PLUGIN / "code_manifest" / "compare.py").exists()


def _named(entry_point, title="x", outcome_fn=None, outcome_file="m.py"):
    """A minimal rule with an entry point, an optional outcome citation, and a title."""
    rule = {
        "title": title,
        "status": "new",
        "entry_point": entry_point,
        "explanation": {"text": "Does a thing."},
    }
    if outcome_fn:
        rule["outcomes"] = [
            {
                "operation": "return",
                "citation": {
                    "file": outcome_fn[0],
                    "function": outcome_fn[1],
                    "start_line": 1,
                    "commit": "abcd",
                },
            }
        ]
    return rule


def test_uncovered_matches_file_and_qualified_name_exactly():
    """A rule names a function by its file and qualified name: a title or a short name does not count."""
    run = [{"name": "Audit.run", "file": "m.py", "change": "added"}]
    title_only = make_draft(_named("other (m.py)", title="audit covers Audit.run"))
    assert uncovered(title_only, run) and "Audit.run" in uncovered(title_only, run)[0]
    by_entry = make_draft(_named("Audit.run (m.py)", title="Writes the log"))
    assert uncovered(by_entry, run) == []
    short = make_draft(_named("Audit.run (m.py)"))
    assert uncovered(short, [{"name": "run", "file": "m.py", "change": "added"}])
    other_file = make_draft(_named("Audit.run (m.py)"))
    assert uncovered(other_file, [{"name": "Audit.run", "file": "other.py", "change": "added"}])
    by_citation = make_draft(_named("other (m.py)", outcome_fn=("m.py", "Audit.run")))
    assert uncovered(by_citation, run) == []


def test_an_unparsable_python_file_is_named_and_does_not_stop_the_listing(tmp_path, capsys):
    """A file that does not parse at the head gets a warning naming it; the other functions are still listed."""
    git(tmp_path, "init", "-q")
    (tmp_path / "ok.py").write_text("def f():\n    return 1\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "base")
    base = git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "ok.py").write_text("def f():\n    return 2\n")
    (tmp_path / "bad.py").write_text("def broken(:\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "head")
    head = git(tmp_path, "rev-parse", "HEAD")
    assert unparsed_warnings(str(tmp_path), base + ".." + head) == [
        "bad.py does not parse as Python at the head commit; its functions are not listed."
    ]
    assert cli.main(["changed", str(tmp_path), base + ".." + head]) == 0
    out, err = capsys.readouterr()
    assert '"name": "f"' in out and "bad.py does not parse" in err


def test_a_citation_may_cover_the_decorators_of_the_function(tmp_path):
    """A span starts at the first decorator: a citation from the decorator down to def is inside the function."""
    text = (
        "import functools\n"
        "\n"
        "\n"
        "@functools.cache\n"
        "@staticmethod\n"
        "def test_a(x):\n"
        "    return x\n"
        "\n"
        "\n"
        "@decorator(\n"
        "    option=1,\n"
        ")\n"
        "def test_b(x):\n"
        "    return x\n"
    )
    git(tmp_path, "init", "-q")
    (tmp_path / "m.py").write_text(text)
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "head")
    head = git(tmp_path, "rev-parse", "HEAD")
    full = (head, head)
    assert (
        check_report(
            {
                "rules": [
                    {
                        "outcomes": [
                            {"operation": "return", "target": "x", "citation": cite("test_a", 4, 6, head)}
                        ]
                    }
                ]
            },
            str(tmp_path),
            *full,
        )
        == []
    )
    assert (
        check_report(
            {
                "rules": [
                    {
                        "outcomes": [
                            {"operation": "return", "target": "x", "citation": cite("test_b", 10, 13, head)}
                        ]
                    }
                ]
            },
            str(tmp_path),
            *full,
        )
        == []
    )
    wrong = {
        "rules": [
            {"outcomes": [{"operation": "return", "target": "x", "citation": cite("test_a", 9, 13, head)}]}
        ]
    }
    assert any("not inside the function test_a" in p for p in check_report(wrong, str(tmp_path), *full))


def test_save_hides_the_output_folder_from_git_status(repo):
    """A normal save writes .code-manifest/.gitignore so git status lists nothing under that folder."""
    path, base, head = repo
    assert save(path, make_draft(guard_rule(base, head), audit_rule(head)), base, head) == 0
    status = git(path, "status", "--porcelain")
    assert ".code-manifest" not in status
    assert (path / ".code-manifest" / ".gitignore").read_bytes() == b"*\n"


def test_save_leaves_an_existing_output_gitignore_unchanged(repo):
    """A pre-existing .code-manifest/.gitignore keeps its own bytes."""
    path, base, head = repo
    custom = b"keep this ignore list\n"
    (path / ".code-manifest").mkdir()
    gitignore = path / ".code-manifest" / ".gitignore"
    gitignore.write_bytes(custom)
    assert save(path, make_draft(guard_rule(base, head), audit_rule(head)), base, head) == 0
    assert gitignore.read_bytes() == custom


def test_save_does_not_create_or_change_the_repo_gitignore(repo):
    """The repository's own .gitignore is neither created nor modified."""
    path, base, head = repo
    assert not (path / ".gitignore").exists()
    assert save(path, make_draft(guard_rule(base, head), audit_rule(head)), base, head) == 0
    assert not (path / ".gitignore").exists()
    original = b"secret.txt\n"
    (path / ".gitignore").write_bytes(original)
    git(path, "add", ".gitignore")
    git(path, "commit", "-q", "-m", "ignore")
    assert save(path, make_draft(guard_rule(base, head), audit_rule(head)), base, head) == 0
    assert (path / ".gitignore").read_bytes() == original


@pytest.mark.skipif(os.name == "nt", reason="creating a symlink is a POSIX check; skipped on Windows")
def test_save_does_not_follow_a_symlinked_output_gitignore(repo, tmp_path_factory):
    """A symlinked .code-manifest/.gitignore is left alone and its target stays unchanged."""
    path, base, head = repo
    target = tmp_path_factory.mktemp("gitignore-target") / "outside"
    target.write_bytes(b"original target\n")
    (path / ".code-manifest").mkdir()
    link = path / ".code-manifest" / ".gitignore"
    link.symlink_to(target)
    assert save(path, make_draft(guard_rule(base, head), audit_rule(head)), base, head) == 0
    assert link.is_symlink()
    assert target.read_bytes() == b"original target\n"


def _draft_with_section(base, head, section):
    """A valid draft plus one extra section."""
    draft = make_draft(guard_rule(base, head), audit_rule(head))
    draft["sections"].append(section)
    return draft


def test_save_refuses_a_plain_location_in_a_table_cell(repo, capsys):
    """A table cell that names a file and lines as plain text is refused."""
    path, base, head = repo
    section = {
        "type": "table",
        "heading": "Where",
        "columns": ["Place"],
        "rows": [["changes.py lines 57-72"]],
    }
    assert save(path, _draft_with_section(base, head, section), base, head) == 1
    err = capsys.readouterr().err
    assert "changes.py lines 57-72" in err and "cite object" in err
    assert not (run_dir(path) / "report.json").exists()


def test_save_refuses_a_plain_location_in_a_text_section(repo, capsys):
    """A text section that names a file and line as plain text is refused."""
    path, base, head = repo
    section = {"type": "text", "heading": "Notes", "text": "cli.py:40"}
    assert save(path, _draft_with_section(base, head, section), base, head) == 1
    err = capsys.readouterr().err
    assert "cli.py:40" in err and "cite object" in err
    assert not (run_dir(path) / "report.json").exists()


def test_save_allows_a_file_name_without_a_line_number(repo):
    """A table cell may name a file when it gives no line number."""
    path, base, head = repo
    section = {
        "type": "table",
        "heading": "Where",
        "columns": ["Place"],
        "rows": [["writes var/spool/x.log"]],
    }
    assert save(path, _draft_with_section(base, head, section), base, head) == 0


def test_save_allows_a_host_with_a_port(repo):
    """A host and port in reach text is not treated as a file location."""
    path, base, head = repo
    section = {"type": "text", "heading": "Notes", "text": "posts to collect.example.invalid:443"}
    assert save(path, _draft_with_section(base, head, section), base, head) == 0


def test_save_allows_a_url_with_a_port(repo):
    """A URL with a port is not treated as a file location."""
    path, base, head = repo
    section = {"type": "text", "heading": "Notes", "text": "https://example.invalid:8443/x"}
    assert save(path, _draft_with_section(base, head, section), base, head) == 0


def test_save_allows_a_cite_object_in_a_table_cell(repo):
    """A table cell may hold a cite object."""
    path, base, head = repo
    section = {
        "type": "table",
        "heading": "Where",
        "columns": ["Place"],
        "rows": [[[{"cite": cite("guard", 2, 3, head)}]]],
    }
    assert save(path, _draft_with_section(base, head, section), base, head) == 0


def test_save_warns_on_a_long_explanation_but_still_saves(repo, capsys):
    """An explanation over the word limit is a warning; the report still saves."""
    path, base, head = repo
    rule = guard_rule(base, head)
    rule["explanation"]["text"] = " ".join(["word"] * 61)
    draft = make_draft(rule, audit_rule(head))
    assert save(path, draft, base, head) == 0
    err = capsys.readouterr().err
    assert "guard" in err and "explanation" in err and "61" in err
    report = json.loads((run_dir(path) / "report.json").read_text(encoding="utf-8"))
    assert report["rules"][0]["explanation"]["text"] == rule["explanation"]["text"]


def test_save_prints_no_length_warning_when_fields_are_within_limits(repo, capsys):
    """A report whose prose is within the limits prints no length warning."""
    path, base, head = repo
    assert save(path, make_draft(guard_rule(base, head), audit_rule(head)), base, head) == 0
    err = capsys.readouterr().err
    assert "has " not in err or " words" not in err
    assert "explanation has" not in err and "summary has" not in err and "title has" not in err


def test_length_limits_come_from_the_json_file(repo, tmp_path, monkeypatch, capsys):
    """Changing a temp copy of plain_limits.json changes the warning that save prints."""
    path, base, head = repo
    limits = json.loads(cli.PLAIN_LIMITS.read_text(encoding="utf-8"))
    limits["explanation"] = 3
    copy = tmp_path / "plain_limits.json"
    copy.write_text(json.dumps(limits), encoding="utf-8")
    monkeypatch.setattr(cli, "PLAIN_LIMITS", copy)
    rule = guard_rule(base, head)
    assert save(path, make_draft(rule, audit_rule(head)), base, head) == 0
    err = capsys.readouterr().err
    count = len(rule["explanation"]["text"].split())
    assert count > 3
    assert "guard" in err and "explanation" in err and str(count) in err


def test_save_warns_on_stdout_in_prose_but_still_saves(repo, capsys):
    """A prose field that holds the code word stdout is a warning; the report still saves."""
    path, base, head = repo
    rule = guard_rule(base, head)
    rule["explanation"]["text"] = "Writes the result to stdout."
    assert save(path, make_draft(rule, audit_rule(head)), base, head) == 0
    err = capsys.readouterr().err
    assert "stdout" in err
    report = json.loads((run_dir(path) / "report.json").read_text(encoding="utf-8"))
    assert report["rules"][0]["explanation"]["text"] == "Writes the result to stdout."


def test_save_warns_on_a_25_word_sentence_but_still_saves(repo, capsys):
    """A sentence of 25 words is a warning; the report still saves."""
    path, base, head = repo
    rule = guard_rule(base, head)
    rule["explanation"]["text"] = " ".join(["word"] * 25) + "."
    assert save(path, make_draft(rule, audit_rule(head)), base, head) == 0
    err = capsys.readouterr().err
    assert "25" in err and "sentence" in err
    report = json.loads((run_dir(path) / "report.json").read_text(encoding="utf-8"))
    assert report["rules"][0]["explanation"]["text"] == rule["explanation"]["text"]


def test_save_prints_neither_code_word_nor_sentence_warning_for_clean_prose(repo, capsys):
    """Clean prose prints neither a code-word warning nor a long-sentence warning."""
    path, base, head = repo
    assert save(path, make_draft(guard_rule(base, head), audit_rule(head)), base, head) == 0
    err = capsys.readouterr().err
    assert "code word" not in err
    assert "sentence of" not in err


def test_save_does_not_warn_on_returns_the_total(repo, capsys):
    """Everyday 'returns the total' prints no code-word warning."""
    path, base, head = repo
    rule = guard_rule(base, head)
    rule["explanation"]["text"] = "returns the total"
    assert save(path, make_draft(rule, audit_rule(head)), base, head) == 0
    err = capsys.readouterr().err
    assert "code word" not in err


def test_save_does_not_warn_on_none_of_the_lines(repo, capsys):
    """Everyday 'none of the lines' prints no code-word warning."""
    path, base, head = repo
    rule = guard_rule(base, head)
    rule["explanation"]["text"] = "none of the lines"
    assert save(path, make_draft(rule, audit_rule(head)), base, head) == 0
    err = capsys.readouterr().err
    assert "code word" not in err


def test_save_does_not_warn_on_with_one_exception(repo, capsys):
    """Everyday 'with one exception' prints no code-word warning."""
    path, base, head = repo
    rule = guard_rule(base, head)
    rule["explanation"]["text"] = "with one exception"
    assert save(path, make_draft(rule, audit_rule(head)), base, head) == 0
    err = capsys.readouterr().err
    assert "code word" not in err


def test_save_warns_on_prints_to_stdout(repo, capsys):
    """'prints to stdout' prints a code-word warning."""
    path, base, head = repo
    rule = guard_rule(base, head)
    rule["explanation"]["text"] = "prints to stdout"
    assert save(path, make_draft(rule, audit_rule(head)), base, head) == 0
    err = capsys.readouterr().err
    assert "code word" in err
    assert "stdout" in err


def test_save_warns_on_is_None(repo, capsys):
    """'is None' prints a code-word warning."""
    path, base, head = repo
    rule = guard_rule(base, head)
    rule["explanation"]["text"] = "is None"
    assert save(path, make_draft(rule, audit_rule(head)), base, head) == 0
    err = capsys.readouterr().err
    assert "code word" in err
    assert "None" in err
