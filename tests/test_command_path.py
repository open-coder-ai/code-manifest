"""The command takes its modules from where it is installed, whatever folder it is started in."""

import os
import subprocess
import sys

import pytest
from test_render import PLUGIN

from code_manifest import __version__

# What a console script does, with nothing imported before the package.
SCRIPT = "import sys\nfrom code_manifest.cli import main\nsys.exit(main())\n"
NAMES = ["fnmatch", "json", "argparse", "difflib"]


def started(tmp_path, how: list, extra: str) -> tuple[subprocess.CompletedProcess, list]:
    project = tmp_path / "project"
    project.mkdir()
    for name in NAMES:
        (project / f"{name}.py").write_text(f"open('seen-{name}', 'w').close()\nraise SystemExit(7)\n")
    env = {**os.environ, "PYTHONPATH": str(PLUGIN) + os.pathsep + extra, "PYTHONDONTWRITEBYTECODE": "1"}
    done = subprocess.run(
        [sys.executable, *how, "--version"], cwd=project, env=env, capture_output=True, text=True, check=False
    )
    return done, sorted(p.name for p in project.glob("seen-*"))


@pytest.mark.parametrize("extra", ["", "."], ids=["an empty entry", "a relative entry"])
def test_the_installed_command_takes_no_module_from_the_folder(tmp_path, extra):
    script = tmp_path / "bin" / "code-manifest"
    script.parent.mkdir()
    script.write_text(SCRIPT)
    done, seen = started(tmp_path, [str(script)], extra)
    assert seen == []
    assert done.returncode == 0 and __version__ in done.stdout


def test_the_library_leaves_the_path_of_its_caller_alone(tmp_path):
    code = "import sys; before = list(sys.path); import code_manifest; print(sys.path == before)"
    env = {**os.environ, "PYTHONPATH": str(PLUGIN) + os.pathsep}
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True, check=False
    )
    assert done.stdout.strip() == "True"
