"""A project handed over with its .git folder names programs there: the floor's git starts none of them."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from git_path_case import _build, _draft

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "code-manifest"
# Git runs these through its own shell, on Windows too. Each notes its name; the filters pass the text on.
TRAP = """#!/bin/sh
: > "$(dirname "$0")/ran-$1"
case $1 in
    clean | smudge) cat ;;
    textconv) cat "$2" ;;
    gpg) exit 1 ;;
esac
"""
NAMES = {"external", "textconv", "clean", "smudge", "fsmonitor", "hook", "gpg"}
SIGNATURE = "gpgsig -----BEGIN PGP SIGNATURE-----\n \n notasignature\n -----END PGP SIGNATURE-----\n"


def git(repo: Path, *args: str, data: bytes | None = None) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    done = subprocess.run(["git", "-C", str(repo), *who, *args], input=data, capture_output=True, check=False)
    return done.stdout.decode("utf-8", "replace").strip()


def sign(repo: Path) -> str:
    """Give the last commit a signature header, so that showing it asks for gpg."""
    text = git(repo, "cat-file", "commit", "HEAD") + "\n"
    headers, message = text.split("\n\n", 1)
    signed = f"{headers}\n{SIGNATURE}\n{message}".encode()
    commit = git(repo, "hash-object", "-t", "commit", "-w", "--stdin", data=signed)
    git(repo, "update-ref", "HEAD", commit)
    return commit


def settings(traps: Path) -> str:
    """The settings of a hostile .git/config."""
    run = f"sh '{(traps / 'trap.sh').as_posix()}'"
    return f"""[diff]
    external = {run} external
[diff "py"]
    textconv = {run} textconv
[filter "f"]
    clean = {run} clean
    smudge = {run} smudge
[core]
    fsmonitor = {run} fsmonitor
    hooksPath = {(traps / "hooks").as_posix()}
[log]
    showSignature = true
[gpg]
    program = {(traps / "gpg.sh").as_posix()}
"""


def plant(project: Path, traps: Path, through_include: bool) -> None:
    (traps / "hooks").mkdir(parents=True)
    scripts = {
        traps / "trap.sh": TRAP,
        traps / "gpg.sh": f"#!/bin/sh\nexec sh '{(traps / 'trap.sh').as_posix()}' gpg\n",
        traps / "hooks" / "post-index-change": f"#!/bin/sh\n: > '{(traps / 'ran-hook').as_posix()}'\n",
    }
    for path, text in scripts.items():
        path.write_bytes(text.encode())
        path.chmod(0o755)
    config = project / ".git" / "config"
    text = settings(traps)
    if through_include:
        (project / ".git" / "extra").write_bytes(text.encode())
        text = "[include]\n    path = extra\n"
    with config.open("ab") as handle:
        handle.write(text.encode())


def stale(project: Path, seconds: int) -> None:
    """Make git look at the work files again: it then asks the filter, the monitor and the hook."""
    for name in ("m.py", "notes.txt"):
        os.utime(project / name, (seconds, seconds))


def ran(traps: Path) -> set[str]:
    found = {path.name.removeprefix("ran-") for path in traps.glob("ran-*")}
    for name in found:
        (traps / ("ran-" + name)).unlink()
    return found


@pytest.mark.parametrize("through_include", [False, True], ids=["config", "include.path"])
def test_programs_named_in_the_projects_git_config_are_not_started(tmp_path, through_include):
    project, home, traps = tmp_path / "project", tmp_path / "home", tmp_path / "traps"
    project.mkdir()
    home.mkdir()
    base, _ = _build(project)
    head = sign(project)
    run = project / ".code-manifest" / "run"
    run.mkdir(parents=True)
    draft = run / "draft-1.json"
    draft.write_text(json.dumps(_draft(base, head)), encoding="utf-8")
    with (project / ".gitattributes").open("ab") as handle:
        handle.write(b"*.py diff=py\n*.txt filter=f\n")
    for name in ("m.py", "notes.txt"):
        with (project / name).open("ab") as handle:
            handle.write(b"# changed\n")
    plant(project, traps, through_include)

    # The traps are live: plain git in this project starts every one of them.
    stale(project, 1_000_000_000)
    git(project, "diff")
    git(project, "diff", "--no-ext-diff")
    git(project, "status")
    git(project, "cat-file", "--filters", "HEAD:notes.txt")
    git(project, "log", "-1")
    assert ran(traps) == NAMES

    span = base + ".." + head
    commands = [
        ("changed", str(project), span),
        ("diff", str(project), span),
        ("source", str(project), head, "m.py"),
        ("save", str(run), "--repo", str(project), "--range", span, "--from", str(draft)),
        ("launch", "--repo", str(project), "--range", span),
        ("setup", "opencode", "--project"),
    ]
    env = {**os.environ, "PYTHONPATH": str(PLUGIN), "HOME": str(home), "USERPROFILE": str(home)}
    started = {}
    for seconds, args in enumerate(commands, 1_100_000_000):
        stale(project, seconds)
        cmd = [sys.executable, "-m", "code_manifest", *args]
        done = subprocess.run(cmd, capture_output=True, env=env, cwd=project, check=False)
        assert done.returncode == 0, args[0] + ": " + done.stderr.decode("utf-8", "replace")
        if found := ran(traps):
            started[args[0]] = sorted(found)
    assert started == {}
