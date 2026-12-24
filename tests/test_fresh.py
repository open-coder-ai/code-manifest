"""Earlier runs are moved out of the way, copied texts are counted, and save's two new warnings."""

import json
import os

import pytest
import test_floor
from test_floor import PLUGIN, ROOT, audit_rule, git, guard_rule, make_draft, run_dir, save

from code_manifest import cli

repo = test_floor.repo  # the fixture: a base and a head commit of m.py
COPIED = ROOT / "tests" / "fixtures" / "copied"
PAGES = ("code-manifest-report.html", "code-manifest-report-m.py.html")
OWN = ("draft-1.json", "draft-2.json", "report.json", *PAGES, "flow-tries.json")


def launch(path, base, head, *extra):
    """Run launch and return its exit code."""
    return cli.main(["launch", "--repo", str(path), "--range", base + ".." + head, "--print", *extra])


def fill_run(path, names=OWN):
    """Leave files of an earlier run in the run folder, each holding its own name."""
    run_dir(path).mkdir(parents=True, exist_ok=True)
    for name in names:
        (run_dir(path) / name).write_text(name, encoding="utf-8")


def earlier(path, number):
    """A numbered folder of earlier run files."""
    return path / ".code-manifest" / "earlier" / str(number)


def texts_of(folder):
    """The files of a folder by name, with their text."""
    return {p.name: p.read_text(encoding="utf-8") for p in folder.iterdir()}


def test_launch_moves_the_earlier_run_out_of_the_way(repo, capsys):
    """Every file the floor wrote moves to earlier/1, then earlier/2; none is deleted or overwritten."""
    path, base, head = repo
    fill_run(path)
    assert launch(path, base, head) == 0
    out = capsys.readouterr()
    assert list(run_dir(path).iterdir()) == []
    assert texts_of(earlier(path, 1)) == {name: name for name in OWN}
    assert out.out == cli.launch_prompt(str(path), base + ".." + head)
    # The note names no folder: a host that joins stderr to stdout would hand its path to the explainer.
    assert "set the earlier run's files aside" in out.err and "earlier/" not in out.err
    assert git(path, "status", "--porcelain") == ""
    fill_run(path, ["report.json"])
    assert launch(path, base, head, "--again") == 0
    assert texts_of(earlier(path, 2)) == {"report.json": "report.json"}
    assert len(texts_of(earlier(path, 1))) == len(OWN)


def test_launch_takes_the_next_free_number_and_leaves_other_files(repo, capsys):
    """Files the floor did not write stay where they are and launch says how many."""
    path, base, head = repo
    fill_run(path, ["report.json", "notes.txt"])
    (run_dir(path) / "draft-9.json").mkdir()
    earlier(path, 7).mkdir(parents=True)
    assert launch(path, base, head) == 0
    assert sorted(p.name for p in run_dir(path).iterdir()) == ["draft-9.json", "notes.txt"]
    assert texts_of(earlier(path, 8)) == {"report.json": "report.json"}
    assert "left in place: 2" in capsys.readouterr().err


def test_launch_continue_moves_nothing(repo, capsys):
    """A second launch with --continue keeps the report just saved."""
    path, base, head = repo
    fill_run(path)
    assert launch(path, base, head, "--continue") == 0
    assert sorted(p.name for p in run_dir(path).iterdir()) == sorted(OWN)
    assert not (path / ".code-manifest" / "earlier").exists()
    assert capsys.readouterr().out == cli.launch_prompt(str(path), base + ".." + head)


def test_refused_launch_moves_nothing_and_a_good_one_does(repo):
    """Inputs are checked before any file is moved."""
    path, base, head = repo
    fill_run(path, ["report.json"])
    assert launch(path, base, "nosuch") == 1
    assert (run_dir(path) / "report.json").is_file()
    assert launch(path, base, head) == 0
    assert (earlier(path, 1) / "report.json").is_file()


def test_a_failed_move_leaves_the_old_files_whole(repo, capsys, monkeypatch):
    """A file that cannot move, as when Windows holds it open, puts the moved ones back."""
    path, base, head = repo
    fill_run(path)
    real, calls = os.rename, []

    def rename(src, dst):
        calls.append(src)
        if len(calls) == 3:
            raise PermissionError(13, "in use")
        real(src, dst)

    monkeypatch.setattr(os, "rename", rename)
    assert launch(path, base, head) == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert str(calls[2]) in out.err and "Close" in out.err
    assert texts_of(run_dir(path)) == {name: name for name in OWN}
    assert list((path / ".code-manifest" / "earlier").iterdir()) == []


def test_two_launches_at_once_lose_no_file(repo, monkeypatch):
    """A second launch that runs in the middle of the first takes the rest; every file survives once."""
    path, base, head = repo
    fill_run(path)
    real, calls = os.rename, []

    def rename(src, dst):
        calls.append(src)
        if len(calls) == 2:
            assert launch(path, base, head) == 0
        real(src, dst)

    monkeypatch.setattr(os, "rename", rename)
    assert launch(path, base, head) == 0
    found = [texts_of(earlier(path, n)) for n in (1, 2)]
    assert sorted([*found[0], *found[1]]) == sorted(OWN)
    assert all(name == text for part in found for name, text in part.items())


@pytest.mark.parametrize("linked", ["run", "earlier"])
def test_launch_follows_no_folder_link_out(repo, tmp_path_factory, capsys, linked):
    """A run or earlier folder that is a link is refused and nothing behind it is touched."""
    path, base, head = repo
    outside = tmp_path_factory.mktemp("outside")
    (outside / "report.json").write_text("mine", encoding="utf-8")
    (path / ".code-manifest").mkdir()
    if linked == "earlier":
        fill_run(path, ["report.json"])
    os.symlink(outside, path / ".code-manifest" / linked, target_is_directory=True)
    assert launch(path, base, head) == 1
    assert "link" in capsys.readouterr().err
    assert texts_of(outside) == {"report.json": "mine"}


def test_launch_leaves_a_linked_file_where_it_is(repo, tmp_path_factory):
    """A link with an own file's name is not a file the floor wrote."""
    path, base, head = repo
    outside = tmp_path_factory.mktemp("outside") / "keep.html"
    outside.write_text("mine", encoding="utf-8")
    fill_run(path, ["report.json"])
    link = run_dir(path) / "code-manifest-report.html"
    os.symlink(outside, link)
    assert launch(path, base, head) == 0
    assert link.is_symlink() and outside.read_text(encoding="utf-8") == "mine"
    assert texts_of(earlier(path, 1)) == {"report.json": "report.json"}


def test_launch_leaves_pages_under_the_old_names_where_they_are(repo, capsys):
    """report.html may be another tool's page, or one an earlier version wrote: it is not moved."""
    path, base, head = repo
    old = ["report.html", "report-m.py.html"]
    fill_run(path, ["report.json", *old])
    assert launch(path, base, head) == 0
    assert texts_of(run_dir(path)) == {name: name for name in old}
    assert texts_of(earlier(path, 1)) == {"report.json": "report.json"}
    assert "left in place: 2" in capsys.readouterr().err


def hand_written(name, base, head):
    """A hand-written draft of the repo fixture's change."""
    text = (COPIED / (name + ".json")).read_text(encoding="utf-8")
    return json.loads(text.replace("__BASE__", base).replace("__HEAD__", head))


def saved(path):
    """The saved report and its page."""
    report = json.loads((run_dir(path) / "report.json").read_text(encoding="utf-8"))
    return report, (run_dir(path) / "code-manifest-report.html").read_text(encoding="utf-8")


def second_run(path, base, head, first, second, capsys):
    """Save one draft, launch again, save another; the second save's report, page and warnings."""
    assert save(path, hand_written(first, base, head), base, head) == 0
    assert launch(path, base, head) == 0
    capsys.readouterr()
    assert save(path, hand_written(second, base, head), base, head) == 0
    return (*saved(path), capsys.readouterr().err)


def test_a_reworded_copy_is_counted_and_an_honest_second_report_is_not(repo, capsys):
    """Two hand-written reports share one text and stay quiet; a reworded copy of the first is caught."""
    path, base, head = repo
    report, page, err = second_run(path, base, head, "honest_a", "honest_b", capsys)
    assert "copied" not in report["run"] and "earlier report" not in err + page
    assert launch(path, base, head) == 0
    assert save(path, hand_written("reworded_copy", base, head), base, head) == 0
    report, page = saved(path)
    assert report["run"]["copied"] == {"same": 6, "of": 10}
    line = "6 of 10 texts are the same as in an earlier report of this change."
    assert line in page and line in capsys.readouterr().err


def test_a_second_save_in_the_same_run_is_not_counted(repo, capsys):
    """Only reports that launch moved are earlier ones."""
    path, base, head = repo
    for _ in range(2):
        assert save(path, hand_written("honest_a", base, head), base, head) == 0
    assert "earlier report" not in capsys.readouterr().err
    assert launch(path, base, head) == 0
    assert save(path, hand_written("honest_a", base, head), base, head) == 0
    assert "10 of 10 texts" in capsys.readouterr().err
    assert cli.main(["usage", str(run_dir(path)), "--total-tokens", "5"]) == 0
    assert "10 of 10 texts" in saved(path)[1]


def test_a_report_of_another_range_is_not_counted(repo, capsys):
    """The base and head must both match."""
    path, base, head = repo
    assert save(path, hand_written("honest_a", base, head), base, head) == 0
    assert launch(path, base, head) == 0
    old = earlier(path, 1) / "report.json"
    report = json.loads(old.read_text(encoding="utf-8"))
    old.write_text(json.dumps({**report, "run": {**report["run"], "base": head}}), encoding="utf-8")
    capsys.readouterr()
    assert save(path, hand_written("honest_a", base, head), base, head) == 0
    assert "earlier report" not in capsys.readouterr().err
    old.write_text(json.dumps(report), encoding="utf-8")
    assert save(path, hand_written("honest_a", base, head), base, head) == 0
    assert "earlier report" in capsys.readouterr().err


def version_draft(files, base, head, words):
    """A report of a version-only change: the same small facts for each settings file."""
    rules = [
        {
            "title": words[0],
            "status": "changed",
            "entry_point": "(top of file) (" + name + ")",
            "explanation": {"text": words[1]},
            "before": {"explanation": {"text": words[2]}},
            "outcomes": [
                {
                    "operation": "declare",
                    "target": words[3],
                    "citation": {"file": name, "start_line": 1, "end_line": 1, "commit": head},
                }
            ],
        }
        for name in files
    ]
    return {**make_draft(*rules), "summary": words[1]}


def test_two_honest_reports_of_a_version_change_give_no_warning(tmp_path, capsys):
    """Short facts and facts that hold a version number match by chance and do not count."""
    path = tmp_path
    files = ["one.json", "two.json", "three.json"]
    git(path, "init", "-q")
    for version in ("1.4.8", "1.4.9"):
        for name in files:
            (path / name).write_text('{"version": "' + version + '"}\n', encoding="utf-8")
        git(path, "add", "-A")
        git(path, "commit", "-q", "-m", version)
    base, head = git(path, "rev-parse", "HEAD~1"), git(path, "rev-parse", "HEAD")
    first = (
        "Raise the version to 1.4.9",
        "The plugin now says it is version 1.4.9.",
        "Before, it said it was version 1.4.8.",
        "version 1.4.9 for this plugin",
    )
    second = (first[0], first[1], "The old version was 1.4.8.", "the number of the new release")
    for words in (first, second):
        assert launch(path, base, head) == 0
        capsys.readouterr()
        assert save(path, version_draft(files, base, head, words), base, head) == 0
        assert "earlier report" not in capsys.readouterr().err
    copied = (
        "Raise the release number in settings",
        "Three settings files now name the newer release.",
        "Each of them named the older one before.",
        "the newer release number for hosts",
    )
    for _ in range(2):
        assert launch(path, base, head) == 0
        capsys.readouterr()
        assert save(path, version_draft(files, base, head, copied), base, head) == 0
    assert "4 of 4 texts" in capsys.readouterr().err


RUNNER = 'import subprocess\n\n\ndef peek(repo, oid):\n    return subprocess.run(["git", "-C", repo, "cat-file", "-p", oid])\n'


def run_draft(base, head, target, operation="run"):
    """A report of the added function peek with one outcome."""
    cite = {"file": "p.py", "function": "peek", "start_line": 5, "end_line": 5, "commit": head}
    return make_draft(
        {
            "title": "Peek at a stored file",
            "status": "new",
            "entry_point": "peek (p.py)",
            "explanation": {"text": "Reads one stored file."},
            "outcomes": [{"operation": operation, "target": target, "citation": cite}],
        }
    )


@pytest.fixture
def runner(tmp_path):
    """A repository whose head adds a function that runs git."""
    git(tmp_path, "init", "-q")
    git(tmp_path, "commit", "-q", "--allow-empty", "-m", "base")
    base = git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "p.py").write_text(RUNNER, encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "head")
    return tmp_path, base, git(tmp_path, "rev-parse", "HEAD")


@pytest.mark.parametrize("operation", ["run", "exec", "Execute", "spawn", "starts"])
def test_a_run_outcome_that_does_not_name_the_program_is_warned(runner, capsys, operation):
    """The target "the changed file" names nothing in the cited lines; naming git is quiet."""
    path, base, head = runner
    assert save(path, run_draft(base, head, "the changed file", operation), base, head) == 0
    assert "name the program" in capsys.readouterr().err
    good = "git to read the first 8,000 bytes of the changed file"
    assert save(path, run_draft(base, head, good, operation), base, head) == 0
    assert "name the program" not in capsys.readouterr().err


def test_a_missing_diagram_is_named_once(repo, capsys):
    """One warning for a new outcome that writes, none with a flow, for a test file or an old outcome."""
    path, base, head = repo
    draft = make_draft(guard_rule(base, head), audit_rule(head))
    assert save(path, draft, base, head) == 0
    assert capsys.readouterr().err.count("no flow diagram") == 1
    quiet = audit_rule(head)
    quiet["before"] = {
        "outcomes": [
            {**quiet["outcomes"][0], "citation": {**quiet["outcomes"][0]["citation"], "commit": base}}
        ]
    }
    tested = {**audit_rule(head), "area": "tests/test_m.py"}
    for rule in (quiet, tested):
        save(path, make_draft(guard_rule(base, head), rule), base, head)
        assert "no flow diagram" not in capsys.readouterr().err


def test_instructions_keep_reports_closed_programs_named_and_terms_whole():
    """The prompt carries the new rules; the skill has no use left for --continue."""
    explainer = cli.launch_prompt("r", "a..b")
    assert "Never open `.code-manifest/earlier`" in explainer
    assert "names the program" in explainer and "another repository kept inside this one" in explainer
    skill = (PLUGIN / "skills" / "code-manifest" / "SKILL.md").read_text(encoding="utf-8")
    assert "launch --continue" not in skill


def marker(path):
    """The file that says a range was started."""
    return path / ".code-manifest" / "launch.json"


def test_a_second_start_of_the_same_range_is_refused_until_a_report_is_saved(repo, capsys):
    """The marker holds only the range and time; a refusal moves nothing."""
    path, base, head = repo
    assert launch(path, base, head) == 0
    assert set(json.loads(marker(path).read_text(encoding="utf-8"))) == {"range", "time"}
    fill_run(path, ["draft-1.json"])
    capsys.readouterr()
    assert cli.main(["launch", "--repo", str(path), "--range", "HEAD~1..HEAD"]) == 1
    out = capsys.readouterr()
    assert out.out == "" and "write the report yourself" in out.err and "launch --again" in out.err
    assert (run_dir(path) / "draft-1.json").is_file()
    assert launch(path, base, head, "--continue") == 0
    assert launch(path, base, head, "--again") == 0
    assert (earlier(path, 1) / "draft-1.json").is_file()
    assert save(path, hand_written("honest_a", base, head), base, head) == 0
    assert launch(path, base, head) == 0
    assert launch(path, base, head) == 1


def test_another_range_may_start(repo):
    """Only the same base and head are refused."""
    path, base, head = repo
    assert launch(path, base, head) == 0
    assert launch(path, base, head) == 1
    assert launch(path, base, base) == 0


@pytest.mark.parametrize(
    "content",
    [
        "{",
        "[]",
        '{"range": 5}',
        '{"range": "RANGE", "time": "soon"}',
        '{"range": "RANGE", "time": NaN}',
        '{"range": "RANGE", "time": 1' + "0" * 400 + "}",
        '{"range": "RANGE", "time": OLD}',
        '{"range": "RANGE", "time": LATER}',
    ],
    ids=["broken", "list", "no-time", "text-time", "nan", "huge", "hour-old", "future"],
)
def test_a_broken_old_or_future_marker_never_blocks(repo, content):
    """A marker that is not a recent time of this range is ignored."""
    path, base, head = repo
    assert launch(path, base, head) == 0
    assert launch(path, base, head) == 1
    now = json.loads(marker(path).read_text(encoding="utf-8"))["time"]
    text = content.replace("RANGE", base + ".." + head).replace("OLD", str(now - 3601))
    marker(path).write_text(text.replace("LATER", str(now + 3600)), encoding="utf-8")
    assert launch(path, base, head) == 0


def test_the_marker_is_never_written_through_a_link(repo, tmp_path_factory):
    """A linked marker is replaced, not followed."""
    path, base, head = repo
    outside = tmp_path_factory.mktemp("outside") / "keep.json"
    outside.write_text("mine", encoding="utf-8")
    (path / ".code-manifest").mkdir()
    os.symlink(outside, marker(path))
    assert launch(path, base, head) == 0
    assert outside.read_text(encoding="utf-8") == "mine" and not marker(path).is_symlink()


def test_the_prompt_forbids_a_second_agent_and_the_skill_trusts_the_saved_file():
    """Role first, a new draft number, product code only, and the report decides."""
    body = cli.launch_prompt("r", "a..b").partition("\n\n")[2]
    first = " ".join(body.partition("\n\n")[0].split())
    assert first.startswith("You are the explainer:")
    assert "Never load the code-manifest skill, run `launch` or start an agent." in first
    assert "say exactly that and stop" in first
    assert "temporary files" in body
    explainer = " ".join(cli.launch_prompt("r", "a..b").split())
    assert "No shell or no way to write" in explainer
    assert (
        "next free number" in explainer and "never write over or into a draft you did not write" in explainer
    )
    assert "draft-1.json" not in explainer
    skill = " ".join((PLUGIN / "skills" / "code-manifest" / "SKILL.md").read_text(encoding="utf-8").split())
    assert "The saved file decides, never the agent's reply" in skill and "launch --again" in skill
    hosts = (PLUGIN / "skills" / "code-manifest" / "references" / "hosts.md").read_text(encoding="utf-8")
    assert hosts.count("`code-manifest-explainer`") >= 2 and "GitHub Copilot: use the" in hosts


COPILOT = PLUGIN / "copilot" / "agents"


@pytest.mark.parametrize(("role", "tools"), [("explainer", ["read", "search", "edit", "execute"])])
def test_copilot_agents_use_its_tool_names_and_the_same_text(role, tools):
    """Copilot ignores names it does not know, so the agents name its own tools."""
    text = (COPILOT / f"code-manifest-{role}.agent.md").read_text(encoding="utf-8")
    head, _, body = text.partition("\n---\n\n")
    assert json.loads(head.split("tools: ")[1].splitlines()[0]) == tools
    packaged = PLUGIN / "code_manifest" / "prompt_templates" / (role + ".md")
    assert body == packaged.read_text(encoding="utf-8")
    manifest = json.loads((PLUGIN / ".github" / "plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["agents"] == "copilot/agents/"
    assert "Copilot cannot limit the shell" in (ROOT / "README.md").read_text(encoding="utf-8")


def table(cell):
    """A report whose one table holds this cell."""
    report = json.loads((ROOT / "tests" / "fixtures" / "explain.report.json").read_text(encoding="utf-8"))
    report["sections"] = [
        {"type": "table", "heading": "Reach", "columns": ["What", "Citation"], "rows": [["x", cell]]}
    ]
    return report


WRAPPED = {"cite": {"file": "m.py", "start_line": 1, "commit": "abcd"}}


def test_a_wrong_table_cell_is_told_what_is_wrong():
    """The message is the table's own, at the cell, not another section type's."""
    assert cli.schema_problems(table([WRAPPED])) == []
    (problem,) = cli.schema_problems(table(WRAPPED))
    assert problem.startswith("sections/0/rows/0/1: ") and "not of type 'string', 'array'" in problem
    missing = cli.schema_problems(table([{"cite": {"file": "m.py"}}]))
    assert missing and all(p.startswith("sections/0/rows/0/1/0/cite: ") for p in missing)
    assert any("'commit' is a required property" in p for p in missing)
    unknown = table("x")
    unknown["sections"][0]["type"] = "tabel"
    (problem,) = cli.schema_problems(unknown)
    assert '"tabel" is not one of ["text", "functions", "table"]' in problem


def test_a_marker_that_cannot_be_written_does_not_stop_the_launch(repo, capsys):
    """A file where the folder should be only loses the guard, and --again is the only other new flag."""
    path, base, head = repo
    (path / ".code-manifest").write_text("mine", encoding="utf-8")
    for extra in ((), (), ("--again",)):
        assert launch(path, base, head, *extra) == 0
    with pytest.raises(SystemExit):
        launch(path, base, head, "--again", "--continue")
