"""Windows: path forms, git invocation, encodings, line endings and the launchers."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_floor import AFTER, BEFORE, git

from code_manifest import cli
from code_manifest.cite import check_report
from code_manifest.ids import norm_file, read_source

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "code-manifest"
NT = os.name == "nt"
# A console that cannot encode the arrow and a locale that cannot decode it: what a Windows box can be.
OLD_WORLD = {"PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0", "LC_ALL": "C", "PYTHONIOENCODING": "cp1252"}


def floor(*args, env=None):
    """Run the floor as a child process with the repository on PYTHONPATH."""
    base = {**os.environ, "PYTHONPATH": str(PLUGIN), **(env or {})}
    return subprocess.run(
        [sys.executable, "-m", "code_manifest", *args], capture_output=True, env=base, check=False
    )


@pytest.fixture
def pkg(tmp_path):
    """A repository whose only file is pkg/m.py, holding an arrow and an e acute; returns (path, base, head)."""
    git(tmp_path, "init", "-q")
    (tmp_path / "pkg").mkdir()
    for text in (BEFORE, AFTER + "\n# \u2192 caf\u00e9\n"):
        (tmp_path / "pkg" / "m.py").write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
        git(tmp_path, "add", "-A")
        git(tmp_path, "commit", "-q", "-m", "c")
    return tmp_path, git(tmp_path, "rev-parse", "HEAD~1"), git(tmp_path, "rev-parse", "HEAD")


@pytest.mark.parametrize(
    ("given", "want"),
    [
        ("pkg/m.py", "pkg/m.py"),
        ("pkg\\m.py", "pkg/m.py"),
        (".\\pkg\\m.py", "pkg/m.py"),
        ("./pkg//m.py", "pkg/m.py"),
        ("pkg\\sub/m.py", "pkg/sub/m.py"),
    ],
)
def test_file_names_in_citations_use_git_separators(given, want):
    """A citation written with Windows separators names the same file as one written with slashes."""
    assert norm_file(given) == want


def test_a_backslash_citation_reads_the_same_source(pkg):
    """git show wants slashes: a citation of pkg\\m.py must find pkg/m.py at the commit."""
    path, _, head = pkg
    assert read_source(str(path), head, "pkg\\m.py") == read_source(str(path), head, "pkg/m.py") is not None
    assert read_source(str(path), head, "pkg\\other.py") is None


def test_check_report_accepts_a_backslash_citation(pkg):
    """The citation check passes for a Windows-style file name and still fails for a wrong line."""
    path, base, head = pkg

    def report(file, lo):
        """A one-rule report citing guard."""
        cite = {"file": file, "function": "guard", "start_line": lo, "end_line": lo, "commit": head}
        return {"rules": [{"decisions": [{"condition": "user.is_anonymous", "citation": cite}]}]}

    assert check_report(report("pkg\\m.py", 2), str(path), base, head) == []
    assert check_report(report("pkg\\m.py", 1), str(path), base, head) != []


def test_source_command_survives_a_legacy_locale(pkg):
    """`source` prints a file with an arrow and an e acute although locale and console are not UTF-8."""
    path, _, head = pkg
    done = floor("source", str(path), head, "pkg/m.py", env=OLD_WORLD)
    assert done.returncode == 0, done.stderr.decode()
    assert "\u2192 caf\u00e9".encode("utf-8") in done.stdout


def test_diff_and_changed_survive_a_legacy_locale(pkg):
    """git output with non-ASCII text is decoded as UTF-8 whatever the locale says."""
    path, base, head = pkg
    for cmd in ("diff", "changed"):
        done = floor(cmd, str(path), base + ".." + head, env=OLD_WORLD)
        assert done.returncode == 0, done.stderr.decode()
    assert "caf\u00e9".encode("utf-8") in floor("diff", str(path), base + ".." + head, env=OLD_WORLD).stdout


def test_launch_prompt_keeps_a_windows_repo_path_whole():
    """Backslashes in the repository path reach the prompt untouched (no regex escape eats them)."""
    repo = "C:\\Users\\dev\\my repo\\1\\g<0>"
    assert repo in cli.launch_prompt(repo, "main..topic")


def test_saved_report_uses_unix_line_endings(pkg, tmp_path):
    """report.json is written with LF on every platform, so a diff of it is the same everywhere."""
    out = tmp_path / "report.json"
    cli.write_report(out, {"a": 1})
    assert b"\r" not in out.read_bytes() and out.read_bytes().endswith(b"}\n")


def test_posix_launcher_finds_a_python_when_python3_is_a_stub(tmp_path):
    """On Windows `python3` can be a Store stub that fails: the launcher tries `python` next."""
    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("no POSIX shell on this machine")
    stub = tmp_path / "stubs"
    stub.mkdir()
    (stub / "python3").write_text("#!/bin/sh\nexit 9\n")
    (stub / "python").write_text('#!/bin/sh\nexec "$REAL_PYTHON" "$@"\n')
    for f in stub.iterdir():
        f.chmod(0o755)
    env = {"PATH": str(stub) + os.pathsep + "/usr/bin" + os.pathsep + "/bin", "REAL_PYTHON": sys.executable}
    done = subprocess.run(
        [sh, str(PLUGIN / "bin" / "code-manifest"), "schema"], capture_output=True, env=env, check=False
    )
    assert done.returncode == 0, done.stderr.decode()
    assert b'"$schema"' in done.stdout


def test_posix_launcher_says_when_there_is_no_python(tmp_path):
    """No usable Python: a clear message and status 127, not a stack trace."""
    sh = shutil.which("sh")
    if sh is None:
        pytest.skip("no POSIX shell on this machine")
    empty = tmp_path / "empty"
    empty.mkdir()
    done = subprocess.run(
        [sh, str(PLUGIN / "bin" / "code-manifest"), "schema"],
        capture_output=True,
        env={"PATH": str(empty)},
        check=False,
    )
    assert done.returncode == 127 and b"Python 3.10" in done.stderr


@pytest.mark.skipif(not NT, reason="runs only on native Windows")
def test_cmd_launcher_on_windows(pkg):
    """bin\\code-manifest.cmd runs from cmd.exe with a mixed-slash repository path."""
    path, base, head = pkg
    mixed = str(path).replace("\\", "/") + "\\pkg\\..\\"
    done = subprocess.run(
        [str(PLUGIN / "bin" / "code-manifest.cmd"), "launch", "--repo", mixed, "--range", base + ".." + head],
        capture_output=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr.decode()


@pytest.mark.skipif(not NT, reason="runs only on native Windows")
def test_run_folder_check_ignores_case_and_slash_form_on_windows(pkg):
    """The run folder is recognised however its path is spelled: upper case, forward slashes, trailing dots."""
    path, _, _ = pkg
    run = cli.run_dir(str(path))
    for spelled in (str(run).upper(), str(run).replace("\\", "/"), str(run) + "\\.", str(run) + "\\..\\run"):
        assert cli.out_problem(spelled, str(path)) is None, spelled
    assert cli.out_problem(str(path), str(path)) is not None


def test_cmd_launcher_probes_each_python_before_using_it():
    """Like the sh launcher: py -3 is used only if it is 3.10+, else python is probed, else status 127."""
    lines = (PLUGIN / "bin" / "code-manifest.cmd").read_bytes().decode("ascii").split("\r\n")
    probe = '-c "import sys;sys.exit(sys.version_info<(3,10))" >nul 2>&1'
    at = {
        k: next(i for i, ln in enumerate(lines) if ln.startswith(k))
        for k in ("py -3 -c", "py -3 -m", ":python", "python -c", "python -m", ":none", "exit /b 127")
    }
    assert probe in lines[at["py -3 -c"]] and "goto :python" in lines[at["py -3 -c"]]
    assert probe in lines[at["python -c"]] and "goto :none" in lines[at["python -c"]]
    assert at["py -3 -c"] < at["py -3 -m"] < at[":python"] < at["python -c"] < at["python -m"] < at[":none"]
    assert at[":none"] < at["exit /b 127"]
