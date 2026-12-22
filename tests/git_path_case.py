"""A git repository with fixed dates, and what the floor prints and saves for it.

tests/fixtures/git_path holds this output as made by the floor of 0.4.10, before two folders could be
compared; the git path must still give the same bytes. `python tests/git_path_case.py PLUGIN_DIR OUT` writes
it again.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

FILES = ("changed.json", "diff.txt", "report.json", "save.stderr")
BEFORE = {
    "m.py": "def guard(user):\n    if not user.ok:\n        return 1\n    return user\n",
    "notes.txt": "one\ntwo\n",
    ".gitattributes": "*.dat -diff\n",
    "x.dat": "1\n",
    "deps.lock": "a\n",
}
AFTER = {
    **BEFORE,
    "m.py": "def guard(user):\n    if user.bad:\n        return 1\n    return user\n",
    "notes.txt": "one\nthree\n",
    "x.dat": "2\n",
    "deps.lock": "b\n",
}


def _git(repo, *args):
    who = {f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER") for key, value in (
        ("NAME", "t"), ("EMAIL", "t@example.invalid"), ("DATE", "2000-01-02T03:04:05Z"))}  # fmt: skip
    cmd = ["git", "-C", str(repo), "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args]
    done = subprocess.run(cmd, check=True, capture_output=True, env={**os.environ, **who})
    return done.stdout.decode().strip()


def _build(repo: Path) -> tuple[str, str]:
    _git(repo, "init", "-q")
    commits = []
    for files in (BEFORE, AFTER):
        for name, text in files.items():
            (repo / name).write_bytes(text.encode())
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "c")
        commits.append(_git(repo, "rev-parse", "HEAD"))
    return commits[0], commits[1]


def _draft(base: str, head: str) -> dict:
    def cite(commit, lo, hi):
        return {"file": "m.py", "function": "guard", "start_line": lo, "end_line": hi, "commit": commit}

    rule = {
        "title": "Turn a bad user away",
        "status": "changed",
        "entry_point": "guard (m.py)",
        "explanation": {"text": "Returns one for a user marked bad."},
        "outcomes": [{"operation": "return", "target": "1", "citation": cite(head, 3, 3)}],
        "before": {
            "explanation": {"text": "Returned one for a user not marked ok."},
            "outcomes": [{"operation": "return", "target": "1", "citation": cite(base, 3, 3)}],
        },
    }
    return {"schema_version": "1", "kind": "explain", "project": "p", "summary": "Changes who is turned away.",
            "rules": [rule]}  # fmt: skip


def outputs(plugin: Path, folder: Path) -> dict[str, bytes]:
    """Run changed, diff and save of the floor at plugin on the case built in folder."""
    repo = folder / "repo"
    repo.mkdir()
    base, head = _build(repo)
    run = repo / ".code-manifest" / "run"
    run.mkdir(parents=True)
    (run / "draft-1.json").write_text(json.dumps(_draft(base, head)), encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(plugin), "PYTHONUTF8": "1"}

    def floor(*args):
        cmd = [sys.executable, "-m", "code_manifest", *args]
        done = subprocess.run(cmd, check=True, capture_output=True, env=env, cwd=folder)
        return [part.replace(b"\r\n", b"\n") for part in (done.stdout, done.stderr)]

    span = base + ".." + head
    changed = floor("changed", str(repo), span)[0]
    diff = floor("diff", str(repo), span)[0]
    said = floor("save", str(run), "--repo", str(repo), "--range", span, "--from", str(run / "draft-1.json"))[
        1
    ]
    return dict(zip(FILES, (changed, diff, (run / "report.json").read_bytes(), said), strict=True))


if __name__ == "__main__":
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as scratch:
        for name, data in outputs(Path(sys.argv[1]).resolve(), Path(scratch)).items():
            (out / name).write_bytes(data)
