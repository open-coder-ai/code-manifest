"""A program named git that lies in the project being explained is never started."""

import json
import os
import subprocess
import sys
from pathlib import Path

from git_path_case import _build, _draft

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "code-manifest"
NT = os.name == "nt"
MARK = "stand-in-ran.txt"
# The stand-in only notes beside itself that it ran, then fails.
WINDOWS_STAND_IN = """class StandIn {
    static int Main() {
        string here = System.AppDomain.CurrentDomain.BaseDirectory;
        System.IO.File.AppendAllText(System.IO.Path.Combine(here, "%s"), "ran");
        return 1;
    }
}
"""
POSIX_STAND_IN = '#!/bin/sh\n: > "$(dirname "$0")/%s"\nexit 1\n'


def plant(folder: Path, scratch: Path) -> None:
    """Put the stand-in git into folder, made here from text."""
    if NT:
        source = scratch / "stand_in.cs"
        source.write_text(WINDOWS_STAND_IN % MARK, encoding="ascii")
        compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
        out = "/out:" + str(folder / "git.exe")
        subprocess.run([str(compiler), "/nologo", out, str(source)], check=True, capture_output=True)
    else:
        path = folder / "git"
        path.write_text(POSIX_STAND_IN % MARK, encoding="ascii")
        path.chmod(0o755)


def floor(folder: Path, home: Path, *args: str) -> subprocess.CompletedProcess:
    """Run one floor command from inside folder, as a person who works there does."""
    env = {**os.environ, "PYTHONPATH": str(PLUGIN), "HOME": str(home), "USERPROFILE": str(home)}
    # A machine may turn the current-folder search off; most do not.
    env.pop("NoDefaultCurrentDirectoryInExePath", None)
    cmd = [sys.executable, "-m", "code_manifest", *args]
    return subprocess.run(cmd, capture_output=True, env=env, cwd=folder, check=False)


def test_a_git_in_the_project_is_not_started(tmp_path):
    """launch, save and setup, run in a project that holds its own git, use the person's git."""
    project, home = tmp_path / "project", tmp_path / "home"
    project.mkdir()
    home.mkdir()
    base, head = _build(project)
    run = project / ".code-manifest" / "run"
    run.mkdir(parents=True)
    draft = run / "draft-1.json"
    draft.write_text(json.dumps(_draft(base, head)), encoding="utf-8")
    plant(project, tmp_path)
    span = base + ".." + head
    commands = {
        "save": ("save", str(run), "--repo", str(project), "--range", span, "--from", str(draft)),
        # After save: launch moves the run folder, draft included, aside.
        "launch": ("launch", "--repo", str(project), "--range", span),
        "setup": ("setup", "opencode", "--project"),
    }
    done, started = {}, []
    for name, args in commands.items():
        done[name] = floor(project, home, *args)
        if (project / MARK).exists():
            started.append(name)
            (project / MARK).unlink()
    assert started == [], "the project's own git was started by: " + ", ".join(started)
    for name, result in done.items():
        assert result.returncode == 0, name + ": " + result.stderr.decode("utf-8", "replace")
