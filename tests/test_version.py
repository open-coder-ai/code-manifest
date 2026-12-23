"""One version number: the command, the manifests, the skills and the foot of every page.

A person can have two copies: the plugin, and a `code-manifest` that pip installed weeks before and that comes
first on the PATH. The skills say which version they are, so an older command stops instead of running.
"""

import json
import os
import re
import shutil
import subprocess
import sys

import pytest
from test_floor import git, run_dir, save
from test_large import big
from test_regions import commit_pair, draft, rule
from test_render import PLUGIN, ROOT, load, minimal, soup_of

from code_manifest import __version__, cli
from code_manifest.render import SPLIT_ABOVE, render, render_pages

SKILLS = [
    "skills/code-manifest/SKILL.md",
    "skills/check-report/SKILL.md",
    "code_manifest/host_files/SKILL.md",
    "code_manifest/host_files/CHECK_REPORT.md",
]
UPGRADE = 'python -m pip install --upgrade "git+https://github.com/open-coder-ai/code-manifest"'


def feet(page):
    """The lines of a page's foot."""
    return [line.get_text() for line in soup_of(page).select(".foot > div")]


def test_every_place_holds_one_version():
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert f'\nversion = "{__version__}"\n' in project
    manifests = [p for p in PLUGIN.rglob("*plugin.json") if "node_modules" not in p.parts]
    assert len(manifests) > 5
    for path in manifests:
        assert json.loads(path.read_text(encoding="utf-8"))["version"] == __version__, path


def test_the_command_prints_its_version(capsys):
    with pytest.raises(SystemExit) as stop:
        cli.main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out == f"code-manifest {__version__}\n"


@pytest.mark.parametrize("name", SKILLS)
def test_every_skill_file_names_this_version(name):
    text = (PLUGIN / name).read_text(encoding="utf-8")
    given = re.findall(r"--skill-version[ =]+([^\s`]+)", text)
    assert given and set(given) == {__version__}, name
    first = "check" if "CHECK" in name or "check-report" in name else "launch"
    command = re.search(rf"`(code-manifest {first} --repo REPO[^`]*)`", text).group(1)
    assert f"--skill-version {__version__}" in command
    said = " ".join(text.split())
    assert UPGRADE in said and "Never run it yourself" in said


# The page


def test_a_saved_report_holds_the_version_and_a_draft_is_not_believed(tmp_path):
    base, head = commit_pair(tmp_path, {"a.js": "one();\n"}, {"a.js": "two();\n"})
    claimed = {**draft(rule("a.js (a.js)")), "run": {"id": "x", "version": "9.9.9"}}
    assert save(tmp_path, claimed, base, head) == 0
    out = run_dir(tmp_path)
    assert json.loads((out / "report.json").read_text(encoding="utf-8"))["run"]["version"] == __version__
    page = (out / "report.html").read_text(encoding="utf-8")
    assert feet(page)[-1] == f"Made by Code manifest {__version__}"


@pytest.mark.parametrize(
    ("run", "line"),
    [
        ({"id": "r", "version": __version__}, f"Made by Code manifest {__version__}"),
        ({"id": "r", "version": "0.4.1"}, f"Made by Code manifest 0.4.1 · page drawn by {__version__}"),
        ({"id": "r"}, "Made by a version before 0.4.22"),
        (None, "Made by a version before 0.4.22"),
    ],
)
def test_the_foot_says_which_version_made_the_report(run, line):
    report = {**minimal(), **({"run": run} if run else {})}
    assert feet(render(report))[-1] == line


def test_the_version_is_text_on_the_page():
    report = {**minimal(), "run": {"id": "r", "version": "<b>1</b>"}}
    assert "<b>1</b>" not in render(report)


def test_every_page_of_a_split_report_says_it():
    report = {**big(SPLIT_ABOVE + 1), "run": {"id": "r", "version": __version__}}
    pages = render_pages(report)
    assert len(pages) > 1
    for name, page in pages.items():
        assert feet(page)[-1] == f"Made by Code manifest {__version__}", name


def test_drawing_again_keeps_the_version_that_saved(tmp_path):
    report = {**load(), "run": {**load().get("run", {}), "id": "r", "version": "0.4.1"}}
    (tmp_path / "report.json").write_text(json.dumps(report), encoding="utf-8")
    assert cli.main(["usage", str(tmp_path), "--total-tokens", "5"]) == 0
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))["run"]["version"] == "0.4.1"


# An older or newer command


@pytest.fixture
def repo(tmp_path):
    base, head = commit_pair(tmp_path, {"a.js": "one();\n"}, {"a.js": "two();\n"})
    return tmp_path, f"{base}..{head}"


def launch(path, range_, *extra):
    return cli.main(["launch", "--repo", str(path), "--range", range_, *extra])


def test_the_same_version_says_nothing_more(repo, capsys):
    path, range_ = repo
    assert launch(path, range_) == 0
    plain = capsys.readouterr()
    assert launch(path, range_, "--again", "--skill-version", __version__) == 0
    given = capsys.readouterr()
    assert given.out == plain.out
    assert "skill" not in given.err and "upgrade" not in given.err


@pytest.mark.parametrize(
    ("skill", "advice"), [("99.0.0", UPGRADE), ("0.4.1", "update the plugin")], ids=["older", "newer"]
)
def test_another_version_is_said_in_one_line(repo, capsys, skill, advice):
    path, range_ = repo
    assert launch(path, range_, "--skill-version", skill) == 0
    out = capsys.readouterr()
    lines = [x for x in out.err.splitlines() if skill in x]
    assert len(lines) == 1 and lines[0].startswith("code-manifest: ")
    assert __version__ in lines[0] and advice in lines[0]
    assert skill not in out.out


def test_check_says_it_too(tmp_path, capsys):
    assert cli.main(["check", "--repo", str(tmp_path), "--skill-version", "99.0.0"]) == 1
    assert UPGRADE in capsys.readouterr().err


def older_command(folder):
    """A `code-manifest` of 0.4.21 or before, as pip left it: its `launch` knows no version."""
    folder.mkdir()
    program = folder / "old.py"
    program.write_text(
        "import argparse\n"
        "ap = argparse.ArgumentParser(prog='code-manifest')\n"
        "sub = ap.add_subparsers(dest='cmd', required=True)\n"
        "p = sub.add_parser('launch')\n"
        "p.add_argument('--repo', required=True)\n"
        "p.add_argument('--range', required=True)\n"
        "ap.parse_args()\n"
        "print('the old prompt')\n",
        encoding="utf-8",
    )
    if os.name == "nt":
        shim = f'@"{sys.executable}" "{program}" %*\r\n'
        (folder / "code-manifest.cmd").write_bytes(shim.encode("utf-8"))
    else:
        shim = folder / "code-manifest"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{program}" "$@"\n', encoding="utf-8")
        shim.chmod(0o755)


def test_an_older_command_first_on_the_path_is_stopped_by_the_skills_own_line(repo, tmp_path_factory):
    path, range_ = repo
    old = tmp_path_factory.mktemp("installed") / "scripts"
    older_command(old)
    search = os.pathsep.join([str(old), str(PLUGIN / "bin"), os.environ["PATH"]])
    text = (PLUGIN / "skills" / "code-manifest" / "SKILL.md").read_text(encoding="utf-8")
    command = re.search(r"`(code-manifest launch --repo REPO[^`]*)`", text).group(1)
    words = [{"REPO": str(path), "RANGE": range_}.get(w, w) for w in command.split()]
    words[0] = shutil.which(words[0], path=search)
    assert os.path.dirname(words[0]) == str(old)
    done = subprocess.run(
        words, capture_output=True, text=True, env={**os.environ, "PATH": search}, check=False
    )
    assert done.returncode != 0 and done.stdout == ""
    assert "unrecognized arguments: --skill-version" in done.stderr
    said = " ".join(text.split())
    assert "refuses `--skill-version`" in said and "stop" in said and UPGRADE in said


def test_the_repository_holds_no_old_number_in_a_command():
    """git knows every file: no other text passes the option with another number."""
    found = git(ROOT, "grep", "-h", "-E", r"skill-version [0-9]", "--", "plugins")
    assert set(re.findall(r"skill-version (\d+\.\d+\.\d+)", found)) == {__version__}
