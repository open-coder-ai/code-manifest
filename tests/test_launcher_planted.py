"""Nothing that lies in the project is loaded or started by the launchers in bin/."""

import json
import os
import shutil
import subprocess
from pathlib import Path

from git_path_case import _build, _draft

BIN = Path(__file__).resolve().parent.parent / "plugins" / "code-manifest" / "bin"
NT = os.name == "nt"
# Each planted file notes beside itself that it was loaded or started, and does nothing else.
MODULE = 'open(__file__ + ".ran", "w").close()\n'
MODULES = (
    "json.py",
    "ast.py",
    "re.py",
    "pathlib.py",
    "subprocess.py",
    "sitecustomize.py",
    "run_floor.py",
    "code_manifest/__init__.py",
    "code_manifest/__main__.py",
    "code_manifest/cli.py",
)


def launchers() -> list[list[str]]:
    """Every launcher this machine can run, as the start of a command line."""
    sh = shutil.which("sh")
    found = [[sh, str(BIN / "code-manifest")]] if sh else []
    return [[str(BIN / "code-manifest.cmd")], *found] if NT else found


def project_with_draft(folder: Path) -> tuple[list[tuple[str, ...]], str]:
    """A project with two commits; the floor commands to run on it, and the draft report that save reads."""
    base, head = _build(folder)
    run = folder / ".code-manifest" / "run"
    run.mkdir(parents=True)
    draft = run / "draft-1.json"
    span = base + ".." + head
    # launch comes after the others: it moves the run folder aside.
    commands = [
        ("save", str(run), "--repo", str(folder), "--range", span, "--from", str(draft)),
        ("show", str(run)),
        ("usage", str(run), "--total-tokens", "1"),
        ("launch", "--again", "--repo", str(folder), "--range", span),
        ("setup", "opencode", "--project"),
    ]
    return commands, json.dumps(_draft(base, head))


def environment(home: Path, **extra: str) -> dict[str, str]:
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), **extra}
    # A machine may turn the current-folder search off; most do not.
    env.pop("NoDefaultCurrentDirectoryInExePath", None)
    return env


def marks(folder: Path) -> list[str]:
    """The names of the planted files that ran since the last look."""
    found = sorted(folder.rglob("*.ran"))
    for mark in found:
        mark.unlink()
    return [mark.relative_to(folder).as_posix().removesuffix(".ran") for mark in found]


def check(project: Path, env: dict, commands: list[tuple[str, ...]], draft: str) -> None:
    """Run each command with each launcher from inside project: nothing planted runs, and each works."""
    ran, failed = {}, {}
    for launcher in launchers():
        # The launch of the launcher before moved the run folder, draft included, aside.
        run = project / ".code-manifest" / "run"
        run.mkdir(exist_ok=True)
        (run / "draft-1.json").write_text(draft, encoding="utf-8")
        for args in commands:
            name = Path(launcher[-1]).name + " " + args[0]
            done = subprocess.run([*launcher, *args], capture_output=True, env=env, cwd=project, check=False)
            if found := marks(project):
                ran[name] = found
            if done.returncode:
                failed[name] = done.stderr.decode("utf-8", "replace")[-600:]
    assert ran == {}, "code from the project ran"
    assert failed == {}


def test_python_files_in_the_project_are_not_loaded(tmp_path):
    """Files named like the floor's imports, also when PYTHONPATH holds an empty and a relative part."""
    project, home = tmp_path / "project", tmp_path / "home"
    project.mkdir()
    home.mkdir()
    commands, draft = project_with_draft(project)
    for name in MODULES:
        (project / name).parent.mkdir(exist_ok=True)
        (project / name).write_text(MODULE, encoding="ascii")
    check(project, environment(home, PYTHONPATH=os.pathsep.join(["", "."])), commands, draft)


def test_a_python_in_the_project_is_not_started(tmp_path):
    """A py or python in the project, found through the current folder or a relative PATH entry."""
    project, home = tmp_path / "project", tmp_path / "home"
    project.mkdir()
    home.mkdir()
    commands, draft = project_with_draft(project)
    for name in ("py", "python", "python3"):
        script = project / name
        script.write_text('#!/bin/sh\n: > "$0.ran"\nexit 1\n', encoding="ascii")
        script.chmod(0o755)
        if NT:  # cmd.exe looks into the current folder before PATH
            (project / (name + ".cmd")).write_bytes(b'@echo off\r\necho ran>"%~f0.ran"\r\nexit /b 1\r\n')
    path = os.pathsep.join(["", ".", os.environ["PATH"]])
    check(project, environment(home, PATH=path), commands, draft)


def test_the_cmd_launcher_called_by_a_quoted_name(tmp_path):
    """cmd can lose the folder of a batch file that was called as "name": nothing here may stand in for it."""
    if not NT:
        return
    project, home = tmp_path / "project", tmp_path / "home"
    project.mkdir()
    home.mkdir()
    (project / "run_floor.py").write_text(MODULE, encoding="ascii")
    env = environment(home, PATH=os.pathsep.join([str(BIN), os.environ["PATH"]]))
    line = 'cmd /d /s /c ""code-manifest" schema"'
    done = subprocess.run(line, capture_output=True, env=env, cwd=project, check=False)
    assert marks(project) == []
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
