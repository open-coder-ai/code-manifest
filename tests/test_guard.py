"""What the program writes, what its git calls start, and what it takes from outside."""

import json
import os
import subprocess

import pytest
import test_floor
from test_floor import audit_rule, git, guard_rule, make_draft, run_dir, save, write_draft
from test_planted_git_config import plant, ran

from code_manifest import cli, outfile
from code_manifest.ids import git_command

repo = test_floor.repo  # the fixture: a base and a head commit of m.py
PAGE = "code-manifest-report.html"


def link(at, to):
    at.parent.mkdir(parents=True, exist_ok=True)
    try:
        at.symlink_to(to, target_is_directory=to.is_dir())
    except OSError:
        pytest.skip("this system makes no links")


def draft_of(base, head):
    return make_draft(guard_rule(base, head), audit_rule(head))


def saved(path, base, head):
    assert save(path, draft_of(base, head), base, head) == 0
    return run_dir(path)


@pytest.fixture
def victim(tmp_path_factory):
    """A file of the person's, outside every repository."""
    path = tmp_path_factory.mktemp("home") / "notes.txt"
    path.write_text("mine", encoding="utf-8")
    return path


# ---------------------------------------------------------------- what is written


@pytest.mark.parametrize("name", ["report.json", PAGE, "range.json", "flow-tries.json", ".gitignore"])
def test_save_keeps_to_its_own_files(repo, victim, name):
    path, base, head = repo
    at = run_dir(path) / name if name != ".gitignore" else path / ".code-manifest" / name
    link(at, victim)
    save(path, draft_of(base, head), base, head)
    assert victim.read_text(encoding="utf-8") == "mine" and at.is_symlink()


def test_usage_keeps_to_its_own_files(repo, victim, capsys):
    path, base, head = repo
    run = saved(path, base, head)
    link(run / "usage.json", victim)
    assert cli.main(["usage", str(run), "--total-tokens", "5"]) == 1
    assert victim.read_text(encoding="utf-8") == "mine"
    assert "is a link" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["report.json", PAGE])
def test_a_file_that_is_not_ours_is_left_as_it_is(repo, name, capsys):
    path, base, head = repo
    run_dir(path).mkdir(parents=True)
    (run_dir(path) / name).write_text("mine", encoding="utf-8")
    assert save(path, draft_of(base, head), base, head) == 1
    assert (run_dir(path) / name).read_text(encoding="utf-8") == "mine"
    assert "did not write it" in capsys.readouterr().err


def test_yesterdays_report_is_replaced_and_nothing_is_left_beside_it(repo):
    path, base, head = repo
    run = saved(path, base, head)
    before = (run / PAGE).read_bytes()
    (run / PAGE).write_bytes(before.replace(b"guard", b"older"))
    saved(path, base, head)
    assert (run / PAGE).read_bytes() == before
    assert cli.main(["usage", str(run), "--total-tokens", "5"]) == 0
    assert cli.main(["usage", str(run), "--total-tokens", "5"]) == 0
    assert not list(run.glob(".cm-*"))


def test_a_repository_that_lies_under_a_linked_folder_is_written(repo, tmp_path_factory):
    path, base, head = repo
    through = tmp_path_factory.mktemp("elsewhere") / "linked"
    link(through, path)
    assert save(through, draft_of(base, head), base, head) == 0
    assert (run_dir(path) / PAGE).is_file()


def test_show_of_another_folder_removes_and_replaces_only_its_own(repo, tmp_path_factory):
    path, base, head = repo
    folder = tmp_path_factory.mktemp("shown")
    (folder / "report.json").write_bytes((saved(path, base, head) / "report.json").read_bytes())
    (folder / "code-manifest-report-mine.html").write_text("mine", encoding="utf-8")
    assert cli.main(["show", str(folder)]) == 0
    assert (folder / "code-manifest-report-mine.html").read_text(encoding="utf-8") == "mine"
    assert not (folder.parent / ".gitignore").exists()
    (folder / PAGE).write_text("mine", encoding="utf-8")
    assert cli.main(["show", str(folder)]) == 1
    assert (folder / PAGE).read_text(encoding="utf-8") == "mine"


def test_out_replaces_only_a_page_of_ours(repo, victim, capsys):
    path = repo[0]
    assert cli.main(["whole", "page", str(path), "--out", str(victim)]) == 1
    assert victim.read_text(encoding="utf-8") == "mine"
    assert "did not write it" in capsys.readouterr().err


def test_out_writes_a_new_page_and_replaces_it(repo, tmp_path_factory):
    path = repo[0]
    out = tmp_path_factory.mktemp("out") / "page.html"
    for _ in range(2):
        assert cli.main(["whole", "page", str(path), "--out", str(out)]) == 0
    assert outfile.page(out.read_bytes())


def test_out_keeps_inside_the_folder_it_names(repo, victim):
    path = repo[0]
    link(path / "docs", victim.parent)
    assert cli.main(["whole", "page", str(path), "--out", str(path / "docs" / "new.html")]) == 1
    assert not (victim.parent / "new.html").exists()


# ---------------------------------------------------------------- what git starts


def every_call(base, head):
    """One call of each git command the program uses, as it words them."""
    return [
        ("rev-parse", "--git-dir"),
        ("rev-parse", "--show-toplevel"),
        ("rev-parse", "--verify", "--quiet", "--end-of-options", head + "^{commit}"),
        ("show", "--end-of-options", head + ":m.py"),
        ("diff", "--raw", "--numstat", "-z", base, head, "--"),
        ("diff", "-U0", base, head, "--"),
        ("diff", "-M", "--name-status", "-z", base, head, "--"),
        ("diff-tree", "-r", base, head),
        ("rev-list", "--objects", "--missing=print", "--no-walk", base, head),
        ("cat-file", "-p", head + ":m.py"),
        ("cat-file", "--batch"),
        ("cat-file", "--batch-check=%(objectname) %(objectsize)"),
        ("config", "--get-regexp", "^core\\."),
        ("grep", "-a", "-i", "-l", "-z", "-F", "-e", "def", head, "--"),
        ("ls-files", "-z", "--", ":(icase).code-manifest"),
        ("ls-tree", "-r", "-z", "--full-tree", "-l", head),
    ]


def configured(path, traps):
    """A project with many settings of its own; a setting that runs leaves a mark in traps."""
    plant(path, traps, through_include=False)
    with (path / ".git" / "config").open("ab") as handle:
        run = f"sh '{(traps / 'trap.sh').as_posix()}'"
        more = f'[filter "f"]\n    process = {run} clean\n[core]\n    sshCommand = {run} fsmonitor\n'
        handle.write((more + "[diff]\n    submodule = diff\n").encode())
    (path / ".gitattributes").write_bytes(b"*.py diff=py filter=f\n")
    later = 1_100_000_000
    os.utime(path / "m.py", (later, later))


def test_each_git_call_runs_git_alone(repo, tmp_path_factory):
    path, base, head = repo
    traps = tmp_path_factory.mktemp("traps") / "t"
    configured(path, traps)
    for args in every_call(base, head):
        cmd, env = git_command(str(path), *args)
        done = subprocess.run(cmd, env=env, input=b"", capture_output=True, check=False)
        assert done.returncode == 0, (args, done.stderr)
        assert ran(traps) == set(), args


@pytest.mark.parametrize("command", ["plan", "next", "state", "front", "page"])
def test_the_whole_commands_run_git_alone(repo, tmp_path_factory, command):
    path = repo[0]
    traps = tmp_path_factory.mktemp("traps") / "t"
    configured(path, traps)
    assert cli.main(["whole", command, str(path)]) == 0
    assert ran(traps) == set()


def test_the_checker_is_told_a_command_of_this_program(repo, capsys):
    path, base, head = repo
    saved(path, base, head)
    capsys.readouterr()
    assert cli.main(["check", "--repo", str(path), "--print"]) == 0
    said = capsys.readouterr().out
    assert f'`code-manifest diff "{path.resolve()}" "{base}..{head}"`' in said
    assert "git -C" not in said


# ---------------------------------------------------------------- what comes from outside


@pytest.mark.parametrize("command", ["changed", "diff"])
def test_a_range_is_read_only_as_a_range(repo, victim, command, capsys):
    path, _, head = repo
    assert cli.main([command, str(path), "--", f"--output={victim}..{head}"]) == 1
    assert victim.read_text(encoding="utf-8") == "mine"
    assert "commit id" in capsys.readouterr().err


def test_a_revision_is_read_only_as_a_revision(repo, victim, capsys):
    path = repo[0]
    assert cli.main(["source", str(path), "--", f"--output={victim}", "m.py"]) == 1
    assert not victim.with_name(victim.name + ":m.py").exists()
    assert "commit id" in capsys.readouterr().err


@pytest.mark.parametrize(
    "name", ["x$(id)", "x;id", "x&id", "x|id", "x`id`", "x'y", "x>y", "x%y%", "x{a,b}"], ids=lambda _: "name"
)
def test_an_unusual_name_is_given_by_its_commit_id(repo, name, capsys):
    path, base, head = repo
    if os.name != "nt" or not set(name) & set("<>|"):  # Windows cannot hold a branch of such a name
        git(path, "update-ref", "refs/heads/" + name, head)
    assert cli.main(["launch", "--repo", str(path), "--range", f"{base}..{name}"]) == 1
    out = capsys.readouterr()
    assert out.out == "" and "commit ids" in out.err
    assert cli.main(["launch", "--repo", str(path), "--range", f"{base}..{head}"]) == 0


@pytest.mark.parametrize(
    "name", ["feature/a.b", "fix-#12", "c++", "user@topic", "änderung/über", "v1.0_rc=2,x"]
)
def test_an_ordinary_branch_name_works(repo, name, capsys):
    path, base, head = repo
    git(path, "branch", name, head)
    assert cli.main(["changed", str(path), f"{base}..{name}"]) == 0
    assert json.loads(capsys.readouterr().out)["head"] == head
    assert cli.main(["source", str(path), name, "m.py"]) == 0


def test_a_revision_counted_back_from_head_works(repo, capsys):
    path, base, _ = repo
    assert cli.main(["changed", str(path), "HEAD~1..HEAD^0"]) == 0
    assert json.loads(capsys.readouterr().out)["base"] == base


@pytest.mark.parametrize("how", ["absolute", "upwards", "linked"])
def test_source_reads_within_the_repository(repo, victim, how, capsys):
    path = repo[0]
    if how == "linked":
        link(path / "through", victim)
    file = {"absolute": str(victim), "upwards": os.path.relpath(victim, path), "linked": "through"}[how]
    assert cli.main(["source", str(path), "", file]) == 1
    out = capsys.readouterr()
    assert "mine" not in out.out and "outside the repository" in out.err


def test_source_without_a_revision_reads_a_file_of_the_repository(repo, capsys):
    path = repo[0]
    assert cli.main(["source", str(path), "", "m.py"]) == 0
    assert capsys.readouterr().out.startswith("1\tdef guard(user):")


# ---------------------------------------------------------------- a report that came with the project


def keep_report(path):
    git(path, "add", "-f", ".code-manifest/run/report.json", ".code-manifest/run/range.json")
    git(path, "commit", "-q", "-m", "report")


def test_a_report_git_keeps_is_not_taken_for_the_one_saved_here(repo, capsys):
    path, base, head = repo
    run = saved(path, base, head)
    keep_report(path)
    (run / PAGE).unlink()
    kept = (run / "report.json").read_bytes()
    capsys.readouterr()
    for command in (["check", "--repo", str(path)], ["show", str(run)], ["usage", str(run)]):
        assert cli.main(command) == 1, command
        assert "show .code-manifest/run --tracked" in capsys.readouterr().err
    assert not (run / PAGE).exists() and (run / "report.json").read_bytes() == kept
    assert cli.main(["show", str(run), "--tracked"]) == 0
    assert (run / PAGE).is_file()


def test_a_report_saved_here_is_checked_and_drawn(repo):
    path, base, head = repo
    run = saved(path, base, head)
    assert cli.main(["show", str(run)]) == 0
    assert cli.main(["check", "--repo", str(path)]) == 0


def test_a_draft_left_in_git_does_not_keep_a_new_report_back(repo):
    path, base, head = repo
    write_draft(path, draft_of(base, head), "draft-9.json")
    git(path, "add", "-f", ".code-manifest/run/draft-9.json")
    saved(path, base, head)
    assert cli.main(["check", "--repo", str(path)]) == 0
