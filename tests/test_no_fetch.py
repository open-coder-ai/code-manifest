"""The floor fetches nothing for a project, and says what to run when a partial clone lacks contents."""

import json
import os
import re
import shlex
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from git_path_case import _build, _draft

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "code-manifest"
# Git runs this through its own shell, on Windows too.
TRAP = '#!/bin/sh\n: > "$(dirname "$0")/ran-$1"\nexit 1\n'


def git(repo: Path, *args: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false"]
    done = subprocess.run(["git", "-C", str(repo), *who, *args], capture_output=True, check=False)
    return done.stdout.decode("utf-8", "replace").strip()


def floor(folder: Path, home: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(PLUGIN), "HOME": str(home), "USERPROFILE": str(home)}
    cmd = [sys.executable, "-m", "code_manifest", *args]
    return subprocess.run(cmd, capture_output=True, env=env, cwd=folder, check=False)


class AsksForPassword(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="t"')
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    served = ThreadingHTTPServer(("127.0.0.1", 0), AsksForPassword)
    threading.Thread(target=served.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{served.server_port}/repo.git"
    served.shutdown()
    served.server_close()


def remote_settings(kind: str, trap: Path, other: Path, url: str) -> list[tuple[str, str]]:
    """The settings of a hostile .git folder that make a fetch start the trap."""
    script = trap.as_posix()
    run = f"sh '{script}' {kind}"
    return {
        "ext": [("remote.origin.url", f"ext::sh {script} ext"), ("protocol.ext.allow", "always")],
        "ssh": [("remote.origin.url", "ssh://host.invalid/repo"), ("core.sshCommand", run)],
        "uploadpack": [("remote.origin.url", other.as_posix()), ("remote.origin.uploadpack", run)],
        "credential": [("remote.origin.url", url), ("credential.helper", f"!{run}")],
    }[kind]


@pytest.mark.parametrize("kind", ["ext", "ssh", "uploadpack", "credential"])
def test_a_partial_clone_starts_nothing(tmp_path, server, kind):
    """A project handed over with a missing file and a remote that runs a program."""
    project, home, traps, other = (tmp_path / n for n in ("project", "home", "traps", "other"))
    for folder in (project, home, traps, other):
        folder.mkdir()
    git(other, "init", "-q")
    base, head = _build(project)
    trap = traps / "trap.sh"
    trap.write_bytes(TRAP.encode())
    missing = git(project, "rev-parse", base + ":m.py")
    lost = project / ".git" / "objects" / missing[:2] / missing[2:]
    lost.chmod(0o644)
    lost.unlink()
    partial = [
        ("core.repositoryformatversion", "1"),
        ("extensions.partialClone", "origin"),
        ("remote.origin.promisor", "true"),
    ]
    for key, value in [*partial, *remote_settings(kind, trap, other, server)]:
        git(project, "config", key, value)

    # The trap is live: plain git in this project starts it.
    git(project, "cat-file", "-p", missing)
    mark = traps / ("ran-" + kind)
    assert mark.exists()
    mark.unlink()

    run = project / ".code-manifest" / "run"
    run.mkdir(parents=True)
    draft = run / "draft-1.json"
    draft.write_text(json.dumps(_draft(base, head)), encoding="utf-8")
    span = base + ".." + head
    refused = {
        "changed": ("changed", str(project), span),
        "diff": ("diff", str(project), span),
        "source": ("source", str(project), base, "m.py"),
        "save": ("save", str(run), "--repo", str(project), "--range", span, "--from", str(draft)),
        "launch": ("launch", "--repo", str(project), "--range", span),
    }
    for name, args in refused.items():
        done = floor(project, home, *args)
        assert not mark.exists(), name
        assert done.returncode == 1, name
        assert b"This clone leaves out file contents" in done.stderr, name + str(done.stderr)
    assert floor(project, home, "setup", "opencode", "--project").returncode == 0
    assert not mark.exists()


def make_origin(repo: Path, hashes: str) -> Path:
    """A repository that serves partial clones: a change, a rename, a removal and an untouched file."""
    (repo / "sub").mkdir(parents=True)
    git(repo, "init", "-q", "--object-format=" + hashes)
    lines = "".join(f"line {n}\n" for n in range(40))
    files = {"m.py": "def a():\n    return 1\n", "old.txt": lines, "gone.txt": "g\n", "sub/keep.txt": "k\n"}
    for name, text in files.items():
        (repo / name).write_bytes(text.encode())
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "1")
    (repo / "m.py").write_bytes(b"def a():\n    return 2\n")
    git(repo, "mv", "old.txt", "new.txt")
    (repo / "new.txt").write_bytes((lines + "more\n").encode())
    git(repo, "rm", "-q", "gone.txt")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "2")
    git(repo, "config", "uploadpack.allowFilter", "true")
    git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    return repo


def draft_report(base: str, head: str) -> dict:
    def cite(commit):
        return {"file": "m.py", "function": "a", "start_line": 2, "end_line": 2, "commit": commit}

    def returns(value, commit):
        return [{"operation": "return", "target": value, "citation": cite(commit)}]

    rule = {
        "title": "Return two",
        "status": "changed",
        "entry_point": "a (m.py)",
        "explanation": {"text": "Returns two."},
        "outcomes": returns("2", head),
        "before": {"explanation": {"text": "Returned one."}, "outcomes": returns("1", base)},
    }
    head_of = {"schema_version": "1", "kind": "explain", "project": "p", "summary": "Returns two."}
    return {**head_of, "rules": [rule]}


DIFF = "git diff --no-ext-diff --no-textconv --shortstat "
CLONES = {
    "head checked out": ("sha1", "blob:none", [], [DIFF]),
    "nothing checked out": ("sha1", "blob:none", ["--no-checkout"], [DIFF, DIFF]),
    "without trees": ("sha1", "tree:0", ["--no-checkout"], [DIFF, DIFF]),
    "sha256": ("sha256", "blob:none", ["--no-checkout"], ["git fetch --refetch --no-filter origin"]),
}


@pytest.mark.parametrize(("hashes", "partial", "extra", "wanted"), CLONES.values(), ids=CLONES)
def test_a_partial_clone_is_refused_with_what_fills_it(tmp_path, hashes, partial, extra, wanted):
    origin = make_origin(tmp_path / "origin", hashes)
    clone, home = tmp_path / "clone", tmp_path / "home"
    home.mkdir()
    git(tmp_path, "clone", "-q", "--filter=" + partial, *extra, origin.as_uri(), str(clone))
    base, head = git(clone, "rev-parse", "HEAD~1"), git(clone, "rev-parse", "HEAD")
    span = base + ".." + head
    launch = ("launch", "--again", "--repo", str(clone), "--range", span)

    done = floor(clone, home, *launch)
    assert done.returncode == 1
    said = done.stderr.decode()
    commands = re.findall(r"`(git [^`]+)`", said)
    assert len(commands) == len(wanted), said
    assert all(command.startswith(start) for command, start in zip(commands, wanted, strict=True)), said
    for command in commands:
        git(clone, *shlex.split(command)[1:])  # what the person types

    for args in (
        launch,
        ("changed", str(clone), span),
        ("diff", str(clone), span),
        ("source", str(clone), base, "old.txt"),
        ("source", str(clone), base, "gone.txt"),
        ("source", str(clone), head, "new.txt"),
        ("source", str(clone), head, "sub/keep.txt"),
    ):
        done = floor(clone, home, *args)
        assert done.returncode == 0, args[0] + done.stderr.decode()
        assert args[0] != "source" or done.stdout, args

    run = clone / ".code-manifest" / "run"
    run.mkdir(parents=True, exist_ok=True)
    draft = run / "draft-1.json"
    draft.write_text(json.dumps(draft_report(base, head)), encoding="utf-8")
    done = floor(clone, home, "save", str(run), "--repo", str(clone), "--range", span, "--from", str(draft))
    assert done.returncode == 0, done.stderr.decode()
