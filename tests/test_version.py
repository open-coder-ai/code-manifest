"""One version number: the command, the manifests, the skills and the foot of every page.

A person can have two copies: the plugin, and a `code-manifest` that pip installed weeks before and that comes
first on the PATH. The skills say which version they are, so an older command stops instead of running.
"""

import json
import os
import re
import shlex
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
TWO_VERSIONS = [
    "skills/code-manifest/references/two-versions.md",
    "skills/check-report/references/two-versions.md",
    "code_manifest/host_files/code-manifest.two-versions.md",
    "code_manifest/host_files/check-report.two-versions.md",
]
REMOVE = "python -m pip uninstall code-manifest"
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
    # The lines for a command too old to say so itself stand in the reference the skill reads then.
    said = " ".join((text + (PLUGIN / TWO_VERSIONS[SKILLS.index(name)]).read_text(encoding="utf-8")).split())
    assert UPGRADE in said and REMOVE in said and "Never install or remove anything yourself" in said
    assert "older than " + __version__ in said and "wait" in said and "--other-version-ok" in said
    assert "An older command may lack security fixes." in said


# The page


def test_a_saved_report_holds_the_version_and_a_draft_is_not_believed(tmp_path):
    base, head = commit_pair(tmp_path, {"a.js": "one();\n"}, {"a.js": "two();\n"})
    claimed = {**draft(rule("a.js (a.js)")), "run": {"id": "x", "version": "9.9.9"}}
    assert save(tmp_path, claimed, base, head) == 0
    out = run_dir(tmp_path)
    assert json.loads((out / "report.json").read_text(encoding="utf-8"))["run"]["version"] == __version__
    page = (out / "code-manifest-report.html").read_text(encoding="utf-8")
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


# Two versions


@pytest.fixture
def repo(tmp_path_factory):
    path = tmp_path_factory.mktemp("project")
    base, head = commit_pair(path, {"a.js": "one();\n"}, {"a.js": "two();\n"})
    return path, f"{base}..{head}"


def command_on_path(folder, body):
    """A `code-manifest` in folder that runs the Python body, for Linux and Windows."""
    folder.mkdir()
    program = folder / "installed.py"
    program.write_text(body, encoding="utf-8")
    if os.name == "nt":
        shim = f'@"{sys.executable}" "{program}" %*\r\n'
        (folder / "code-manifest.cmd").write_bytes(shim.encode("utf-8"))
    else:
        shim = folder / "code-manifest"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{program}" "$@"\n', encoding="utf-8")
        shim.chmod(0o755)


def of_version(number):
    """This floor, saying it is another version."""
    return (
        f"import sys\nsys.path.insert(0, {str(PLUGIN)!r})\nimport code_manifest\n"
        f"code_manifest.__version__ = {number!r}\n"
        "from code_manifest.cli import main\nraise SystemExit(main())\n"
    )


# A `code-manifest` of 0.4.21 or before, as pip left it: its `launch` knows no version.
TOO_OLD = (
    "import argparse\n"
    "ap = argparse.ArgumentParser(prog='code-manifest')\n"
    "p = ap.add_subparsers(dest='cmd', required=True).add_parser('launch')\n"
    "p.add_argument('--repo', required=True)\n"
    "p.add_argument('--range', required=True)\n"
    "ap.parse_args()\n"
    "print('the old prompt')\n"
)


def skill_command():
    """The first command of the skill, as its text has it."""
    text = (PLUGIN / "skills" / "code-manifest" / "SKILL.md").read_text(encoding="utf-8")
    return re.search(r"`(code-manifest launch --repo REPO[^`]*)`", text).group(1)


def follow(repo, installed, *extra):
    """Run the skill's command with the installed folder first on the PATH, before the plugin's own."""
    path, range_ = repo
    search = os.pathsep.join([str(installed), str(PLUGIN / "bin"), os.environ["PATH"]])
    words = [{"REPO": str(path), "RANGE": range_}.get(w, w) for w in shlex.split(skill_command())]
    words[0] = shutil.which(words[0], path=search)
    assert os.path.dirname(words[0]) == str(installed)
    env = {**os.environ, "PATH": search}
    return subprocess.run([*words, *extra], capture_output=True, encoding="utf-8", env=env, check=False)


HEAD = [
    "code-manifest: Two versions of Code manifest are on this computer.",
    "The plugin is {plugin}, but the command that would run is {number}: {path}",
]
OLDER = [
    "To fix it, run one of these, then start again:",
    f"  update it:  {UPGRADE}",
    f"  or, only in Claude Code, remove it (the plugin brings its own):  {REMOVE}",
    "Or say: go on with {number}.",
]
NEWER = [
    "To fix it, update the plugin, then start again:",
    (
        "  Claude Code:  claude plugin marketplace update code-manifest, then "
        "claude plugin update code-manifest@code-manifest"
    ),
    "  Codex:  codex plugin marketplace upgrade code-manifest, then add the plugin again",
    "  OpenCode or Antigravity:  code-manifest setup opencode (or antigravity)",
    "Or say: go on with {number}.",
]


@pytest.mark.parametrize(
    ("number", "advice"),
    [("0.4.1", OLDER), ("99.0.0", NEWER)],
    ids=["older first on the PATH", "newer first on the PATH"],
)
def test_two_versions_are_said_and_nothing_runs(repo, tmp_path_factory, number, advice):
    installed = tmp_path_factory.mktemp("installed") / "scripts"
    command_on_path(installed, of_version(number))
    done = follow(repo, installed)
    assert done.returncode == 1 and done.stdout == ""
    path = installed / "installed.py"
    wanted = [line.format(plugin=__version__, number=number, path=path) for line in HEAD + advice]
    assert done.stderr.splitlines() == wanted
    assert not (repo[0] / ".code-manifest").exists()
    agreed = follow(repo, installed, "--other-version-ok")
    assert agreed.returncode == 0 and agreed.stdout and "Two versions" not in agreed.stderr


def test_the_same_version_first_on_the_path_says_nothing(repo, tmp_path_factory):
    installed = tmp_path_factory.mktemp("installed") / "scripts"
    command_on_path(installed, of_version(__version__))
    done = follow(repo, installed)
    assert done.returncode == 0 and done.stdout
    assert "version" not in done.stderr.lower()


def test_a_command_too_old_for_the_option_runs_nothing(repo, tmp_path_factory):
    installed = tmp_path_factory.mktemp("installed") / "scripts"
    command_on_path(installed, TOO_OLD)
    done = follow(repo, installed)
    assert done.returncode != 0 and done.stdout == ""
    assert "unrecognized arguments: --skill-version" in done.stderr
    assert not (repo[0] / ".code-manifest").exists()


def test_check_stops_too_and_keeps_no_copy(repo, capsys):
    path, _ = repo
    assert cli.main(["check", "--repo", str(path), "--skill-version", "99.0.0"]) == 1
    assert capsys.readouterr().err.startswith("code-manifest: Two versions")
    assert not (path / ".code-manifest").exists()


@pytest.mark.parametrize("made", [None, "0.4.21"], ids=["no version", "older"])
def test_a_check_of_an_old_report_says_an_older_version_made_it(tmp_path, capsys, made):
    run = run_dir(tmp_path)
    run.mkdir(parents=True)
    block = {"id": "r", "base": "a", "head": "b", **({"version": made} if made else {})}
    (run / "report.json").write_text(json.dumps({"run": block}), encoding="utf-8")
    assert cli.main(["check", "--repo", str(tmp_path)]) == 1
    assert "an older version of Code manifest made the saved report" in capsys.readouterr().err


def test_the_repository_holds_no_old_number_in_a_command():
    """git knows every file: no other text passes the option with another number."""
    found = git(ROOT, "grep", "-h", "-E", r"skill-version [0-9]", "--", "plugins")
    assert set(re.findall(r"skill-version (\d+\.\d+\.\d+)", found)) == {__version__}


def test_every_two_versions_file_is_listed_and_names_only_this_version():
    """A version bump changes each of them; one that is forgotten, or not listed here, turns this red."""
    found = {path.relative_to(PLUGIN).as_posix() for path in PLUGIN.rglob("*two-versions.md")}
    assert found == set(TWO_VERSIONS)
    for name in TWO_VERSIONS:
        text = (PLUGIN / name).read_text(encoding="utf-8")
        assert set(re.findall(r"\d+\.\d+\.\d+", text)) == {__version__}, name


def test_every_skill_file_gives_a_too_old_command_the_same_words():
    texts = [(PLUGIN / name).read_text(encoding="utf-8") for name in TWO_VERSIONS]
    blocks = {re.search(r"```text\n(.*?)```", text, re.DOTALL).group(1) for text in texts}
    assert len(blocks) == 1
