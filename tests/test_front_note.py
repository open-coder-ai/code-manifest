"""An explanation that a check's note changed stands whole on the front; any other gives its first sentence."""

import json

import pytest
import test_floor
from bs4 import BeautifulSoup
from test_check import check, leave_verdict
from test_floor import audit_rule, guard_rule, make_draft, run_dir, write_draft
from test_regions import commit_pair, draft, rule

from code_manifest import cli

repo = test_floor.repo  # the fixture: a base and a head commit of m.py
FIRST = "Anonymous users are sent to the login page."
OLD = "Signed out users are sent there too."
NEW = "A signed out user who is not anonymous is now let through."
NOTES = b'{"verdict": "revise", "notes": [{"field": "explanation", "problem": "p", "where": "m.py:2"}]}'


def save_said(path, base, head, second):
    """Save the two entries, the first explaining itself in two sentences."""
    guard = guard_rule(base, head)
    guard["explanation"] = {**guard["explanation"], "text": f"{FIRST} {second}"}
    source = write_draft(path, make_draft(guard, audit_rule(head)))
    argv = ["save", str(run_dir(path)), "--repo", str(path), "--range", f"{base}..{head}"]
    assert cli.main([*argv, "--from", str(source)]) == 0


def front(path):
    page = (run_dir(path) / "code-manifest-report.html").read_text(encoding="utf-8")
    return " ".join(BeautifulSoup(page, "html.parser").select_one(".gold").get_text(" ").split())


@pytest.fixture
def checked(repo, monkeypatch):
    """A saved report that a checker left one note on; the explainer has not fixed it yet."""
    path, base, head = repo
    save_said(path, base, head, OLD)
    assert check(path) == 0
    leave_verdict(path, monkeypatch, NOTES)
    return repo


def test_without_a_check_the_front_takes_the_first_sentence(repo):
    path, base, head = repo
    save_said(path, base, head, OLD)
    assert FIRST in front(path) and OLD not in front(path)


def test_an_explanation_a_note_changed_is_whole_on_the_front(checked):
    path, base, head = checked
    save_said(path, base, head, NEW)
    assert f"{FIRST} {NEW}" in front(path)


def test_drawing_the_page_again_keeps_it_whole(checked):
    path, base, head = checked
    save_said(path, base, head, NEW)
    assert cli.main(["usage", str(run_dir(path)), "--total-tokens", "5"]) == 0
    assert f"{FIRST} {NEW}" in front(path)


def test_an_explanation_the_fix_left_alone_gives_its_first_sentence(checked):
    path, base, head = checked
    save_said(path, base, head, OLD)
    assert FIRST in front(path) and OLD not in front(path)


def test_after_undo_the_front_is_as_before_the_check(checked):
    path, base, head = checked
    save_said(path, base, head, NEW)
    assert check(path, "--undo") == 0
    assert OLD not in front(path) and NEW not in front(path)


@pytest.mark.parametrize("left", ['{"verdict": "pass"}', None, "not JSON"], ids=["pass", "none", "unread"])
def test_without_a_note_the_front_takes_the_first_sentence(checked, left):
    path, base, head = checked
    notes = run_dir(path) / "check-notes.json"
    if left is None:
        notes.unlink()
    else:
        notes.write_text(left, encoding="utf-8")
    save_said(path, base, head, NEW)
    assert NEW not in front(path)


@pytest.mark.parametrize("kept", ["not JSON", "[]", '{"rules": [1]}', "another range"])
def test_a_copy_that_is_not_of_this_report_changes_nothing(checked, kept):
    path, base, head = checked
    copy = run_dir(path) / "report.before-check.json"
    if kept == "another range":
        made = json.loads(copy.read_text(encoding="utf-8"))
        made["run"]["head"] = base
        kept = json.dumps(made)
    copy.write_text(kept, encoding="utf-8")
    save_said(path, base, head, NEW)
    assert FIRST in front(path) and NEW not in front(path)


def test_what_removed_code_did_is_whole_when_a_note_changed_it(tmp_path, monkeypatch):
    base, head = commit_pair(tmp_path, {"a.js": "log(user);\n", "b.js": "1;\n"}, {"a.js": "1;\n"})

    def save(second):
        removed = rule(
            "a.js (a.js)",
            status="missing",
            before={"explanation": {"text": f"Before, each user was written to the log. {second}"}},
        )
        source = write_draft(tmp_path, draft(removed))
        argv = ["save", str(run_dir(tmp_path)), "--repo", str(tmp_path), "--range", f"{base}..{head}"]
        assert cli.main([*argv, "--from", str(source)]) == 0

    save(OLD)
    assert "written to the log" in front(tmp_path) and OLD not in front(tmp_path)
    assert check(tmp_path) == 0
    leave_verdict(tmp_path, monkeypatch, NOTES)
    save(NEW)
    assert NEW in front(tmp_path)
