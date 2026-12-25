"""What the README, SECURITY.md and the plugin's texts promise about what is run and what is changed."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from git_path_case import _build, _draft
from test_planted_git_config import TRAP, git, plant, ran, sign, stale

from code_manifest import cli
from code_manifest.gitexe import GitMissing, git_exe
from code_manifest.ids import git_command
from code_manifest.render import render_pages
from code_manifest.whole import writers

PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "code-manifest"
POSIX = pytest.mark.skipif(os.name == "nt", reason="the stand-in programs are shell scripts")


def tree(top: Path) -> set[str]:
    """Every file and folder under top, git's own folder aside."""
    return {p.relative_to(top).as_posix() for p in top.rglob("*") if ".git" not in p.parts}


def test_the_code_of_the_project_is_read_and_not_run(tmp_path, monkeypatch):
    """README: "Code manifest reads the code and is built not to run it"."""
    repo, mark = tmp_path / "project", tmp_path / "ran"
    repo.mkdir()
    base, _ = _build(repo)
    marks = (
        f"open({str(mark)!r}, 'w').close()\n"  # leaves the mark however it is run: by name, import or exec
    )
    names = ["setup.py", "conftest.py", "__init__.py", "__main__.py", "sitecustomize.py"]
    for name in ["m.py", *names]:
        with (repo / name).open("a", encoding="utf-8") as out:  # at the end, so the cited lines stay
            out.write(marks)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "marks")
    head = git(repo, "rev-parse", "HEAD")
    span = base + ".." + head
    run = repo / ".code-manifest" / "run"
    run.mkdir(parents=True)
    draft = run / "draft-1.json"
    draft.write_text(json.dumps(_draft(base, head)), encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.chdir(repo)
    for args in (
        ["changed", str(repo), span],
        ["diff", str(repo), span],
        ["source", str(repo), head, "m.py"],
        ["save", str(run), "--repo", str(repo), "--range", span, "--from", str(draft)],
        ["show", str(run)],
        ["launch", "--repo", str(repo), "--range", span],
        ["whole", "plan", str(repo)],
        ["whole", "next", str(repo)],
        ["whole", "page", str(repo)],
    ):
        cli.main(args)
        assert not mark.exists(), args
        if args[0] == "save":
            assert (run / "report.json").is_file(), "the draft was not saved, so nothing was read for it"

    # The mark is live: running one of the files leaves it.
    subprocess.run([sys.executable, str(repo / "m.py")], check=True)
    assert mark.exists()


def test_the_plan_of_a_whole_repository_writes_nothing(tmp_path, monkeypatch, capsys):
    """whole.md: "`code-manifest whole plan REPO` writes nothing"."""
    repo = tmp_path / "project"
    repo.mkdir()
    _build(repo)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    before = tree(tmp_path)
    assert cli.main(["whole", "plan", str(repo)]) == 0
    assert "functions" in capsys.readouterr().out
    assert tree(tmp_path) == before


@POSIX
def test_a_helper_that_writes_sentences_gets_no_tools_and_no_folder_of_the_project(tmp_path, monkeypatch):
    """README: "Small helpers without any tool write the sentences"."""
    repo, bin_, seen = tmp_path / "project", tmp_path / "bin", tmp_path / "seen"
    for folder in (repo, bin_, seen):
        folder.mkdir()
    _build(repo)
    client = bin_ / "claude"
    client.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys, uuid\n"
        f"with open(os.path.join({str(seen)!r}, uuid.uuid4().hex), 'w') as out:\n"
        "    json.dump({'args': sys.argv[1:], 'cwd': os.getcwd(), 'here': os.listdir('.')}, out)\n"
        "print(json.dumps({'result': '{}'}))\n",
        encoding="utf-8",
    )
    client.chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([str(bin_), os.environ["PATH"]]))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.chdir(repo)
    assert writers.find_client(str(repo)) == str(client)
    cli.main(["whole", "write", str(repo), "--small", "small", "--middle", "middle"])

    calls = [json.loads(path.read_text(encoding="utf-8")) for path in seen.iterdir()]
    assert calls, "no helper was started"
    for call in calls:
        args = call["args"]
        assert args[args.index("--tools") + 1] == ""
        assert args[args.index("--setting-sources") + 1] == ""  # no hook or allowance of a settings file
        assert {"--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"} <= set(args)
        assert call["here"] == [] and not Path(call["cwd"]).is_relative_to(repo.resolve())


def program(path: Path) -> None:
    """An executable stand-in that is only ever looked for."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o755)


@POSIX
def test_a_relative_path_entry_is_not_used_from_outside_the_project_either(tmp_path, monkeypatch):
    """gitexe: git, and the client's command, come from absolute PATH entries only."""
    repo, elsewhere = tmp_path / "project", tmp_path / "elsewhere"
    repo.mkdir()
    for name in ("git", "claude"):
        program(elsewhere / "bin" / name)
    monkeypatch.chdir(elsewhere)
    monkeypatch.setenv("PATH", os.pathsep.join(["bin", ".", ""]))
    assert writers.find_client(str(repo)) is None
    with pytest.raises(GitMissing):
        git_exe(str(repo))

    # Both are found when the same folder is named in full.
    monkeypatch.setenv("PATH", str(elsewhere / "bin"))
    assert git_exe(str(repo)) == str(elsewhere / "bin" / "git")
    assert writers.find_client(str(repo)) == str(elsewhere / "bin" / "claude")


@POSIX
def test_no_hook_or_signature_program_of_the_project_runs_on_a_call_that_would_start_it(tmp_path):
    """Calls the program does not make today, so that one added later starts nothing either."""
    project, traps = tmp_path / "project", tmp_path / "traps"
    project.mkdir()
    _build(project)
    git(project, "status")  # a fresh index, before the hooks are planted
    plant(project, traps, through_include=False)
    default = project / ".git" / "hooks" / "post-index-change"
    default.parent.mkdir(exist_ok=True)
    default.write_bytes(TRAP.encode())
    default.chmod(0o755)
    sign(project)
    calls = [("status", "--porcelain"), ("log", "-1")]
    for seconds, args in enumerate(calls, 1_100_000_000):
        stale(project, seconds)
        cmd, env = git_command(str(project), *args)
        done = subprocess.run(cmd, env=env, capture_output=True, check=False)
        assert done.returncode == 0, (args, done.stderr)
        assert ran(traps) == set(), args

    # The traps are live for plain git.
    stale(project, 1_200_000_000)
    git(project, "status")
    git(project, "log", "-1")
    assert {"gpg", "hook"} <= ran(traps)


# What makes a browser run something or fetch something while it shows a page. A plain link does neither.
LOADS = re.compile(
    r"<(?:script|link|iframe|frame|object|embed|base|form)\b|<meta[^>]+http-equiv|@import|url\(\s*['\"]?(?!data:|#)"
    r"|\s(?:src|srcset|action|poster|background)\s*=\s*['\"]?(?!data:)|\son[a-z]+\s*=",
    re.IGNORECASE,
)


def test_no_page_has_a_script_or_loads_anything(tmp_path, monkeypatch):
    """report-schema.md: "the page has no script and loads nothing"."""
    saved = json.loads((Path(__file__).parent / "fixtures" / "explain.report.json").read_text("utf-8"))
    pages = list(render_pages(saved).values())
    repo = tmp_path / "project"
    repo.mkdir()
    _build(repo)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    assert cli.main(["whole", "page", str(repo)]) == 0
    pages += [p.read_text(encoding="utf-8") for p in (repo / ".code-manifest" / "whole").glob("*.html")]
    assert len(pages) >= 2
    for page in pages:
        assert LOADS.findall(page) == []


def said(path: str) -> str:
    """A text of the plugin with its lines joined, so that a sentence is found however it wraps."""
    return " ".join((PLUGIN / path).read_text(encoding="utf-8").split())


@pytest.mark.parametrize(
    ("path", "sentence"),
    [
        ("skills/code-manifest/SKILL.md", "Never install or remove anything yourself."),
        ("skills/check-report/SKILL.md", "Never install or remove anything yourself."),
        ("skills/code-manifest/SKILL.md", "commit messages or any hint."),
        ("skills/code-manifest/references/whole.md", "Then ask for a yes. Start nothing without it."),
    ],
)
def test_the_skill_is_told_what_it_may_not_do_unasked(path, sentence):
    """README: "it first says how much there is and what it will roughly cost, and waits for your yes"."""
    assert sentence in said(path)
