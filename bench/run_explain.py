"""Measure the explainer on a blind set: run, then score. python bench/run_explain.py run|score WORK --set-dir DIR [--set N] [--repo OWNER/NAME] [--root DIR]."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "code-manifest"
sys.path.insert(0, str(PLUGIN))

from code_manifest.impact import changed_functions

CHECKOUT = "psf/requests"
FILES = ["src/requests/sessions.py", "src/requests/adapters.py", "src/requests/auth.py"]
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]


def sh(*cmd: str, cwd: str | None = None) -> str:
    """Run a command and return its output; raise when it fails."""
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=True).stdout


def scope(case: Path, set_id: str) -> list[str]:
    """The files a case's base holds: set 2 keeps its three scope files; other sets use the paths the patch changes."""
    if set_id == "2":
        return FILES
    return [
        line[6:] for line in (case / "change.patch").read_text().splitlines() if line.startswith("+++ b/")
    ]


def make_base(checkout: Path, rev: str, dest: Path, files: list[str]) -> None:
    """A git repository holding the given files at a revision (those that exist there), one commit."""
    if dest.exists():
        return
    sh("git", "init", "-q", str(dest))
    for f in files:
        exists = subprocess.run(
            ["git", "-C", str(checkout), "cat-file", "-e", rev + ":" + f], capture_output=True, check=False
        )
        if exists.returncode:
            continue
        (dest / f).parent.mkdir(parents=True, exist_ok=True)
        (dest / f).write_text(sh("git", "-C", str(checkout), "show", rev + ":" + f))
    sh(*GIT, "-C", str(dest), "add", "-A")
    sh(*GIT, "-C", str(dest), "commit", "-q", "-m", "base")


def run_case(work: Path, root: Path, case: Path, budget: str, repo: str, set_id: str) -> None:
    """Build the case repository (base plus the patch as one commit) and run the skill once."""
    out = work / "cases" / (case.name + ".json")
    if out.exists():
        return
    rev = (case / "base.txt").read_text().strip()
    make_base(root / repo, rev, work / "bases" / rev[:8], scope(case, set_id))
    repo_dir = work / "cases" / case.name
    sh("git", "clone", "-q", str(work / "bases" / rev[:8]), str(repo_dir))
    sh("git", "apply", str(case / "change.patch"), cwd=str(repo_dir))
    sh(*GIT, "-C", str(repo_dir), "commit", "-q", "-am", "change")
    base = sh("git", "-C", str(repo_dir), "rev-parse", "HEAD~1").strip()
    prompt = (
        "Run the /code-manifest skill on the repository "
        + str(repo_dir)
        + " with range "
        + base
        + "..HEAD. Report the summary line."
    )
    cmd = [
        "claude",
        "-p",
        prompt,
        "--plugin-dir",
        str(PLUGIN),
        "--permission-mode",
        "acceptEdits",
        "--allowedTools",
        "Bash(code-manifest:*)",
        "--max-budget-usd",
        budget,
        "--output-format",
        "json",
    ]
    done = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=5400, cwd=str(repo_dir))
    out.write_text(done.stdout or json.dumps({"error": done.stderr[-500:]}))


def named(report: dict, fn: dict) -> bool:
    """True when a rule names the function: in its entry point, title or a cited function."""
    short = fn["name"].split(".")[-1]
    for r in report.get("rules") or []:
        cited = [
            i.get("citation", {}).get("function") or ""
            for k in ("decisions", "outcomes", "trail")
            for i in r.get(k) or []
        ]
        if short in r.get("entry_point", "") + " " + r.get("title", "") or short in {
            c.split(".")[-1] for c in cited
        }:
            return True
    return False


def score(work: Path, set_dir: Path) -> dict:
    """Per case: the touched functions and whether the report names them; then the shares and the cost."""
    key = json.loads((set_dir / "answer-key.json").read_text())
    rows = []
    for rf in sorted((work / "cases").glob("*.json")):
        cid, repo = rf.stem, work / "cases" / rf.stem
        meta = json.loads(rf.read_text())
        base = sh("git", "-C", str(repo), "rev-parse", "HEAD~1").strip()
        touched = changed_functions(str(repo), base + "..HEAD")
        path = repo / ".code-manifest" / "run" / "report.json"
        report = json.loads(path.read_text()) if path.is_file() else None
        flags = [bool(report) and named(report, f) for f in touched]
        rows.append(
            {
                "id": cid,
                "source": key[cid]["source"],
                "kind": key[cid]["kind"],
                "behaviour": isinstance(key[cid]["behaviour_change"], dict),
                "report": report is not None,
                "touched": [f["name"] for f in touched],
                "any_named": any(flags),
                "all_named": bool(flags) and all(flags),
                "rules": len((report or {}).get("rules") or []),
                "cost_usd": meta.get("total_cost_usd"),
                "ms": meta.get("duration_ms"),
            }
        )
    beh = [r for r in rows if r["behaviour"]]
    return {
        "cases": len(rows),
        "with_report": sum(r["report"] for r in rows),
        "behaviour_cases": len(beh),
        "behaviour_any_named": sum(r["any_named"] for r in beh),
        "behaviour_all_named": sum(r["all_named"] for r in beh),
        "all_cases_any_named": sum(r["any_named"] for r in rows),
        "mean_cost_usd": round(sum(r["cost_usd"] or 0 for r in rows) / max(len(rows), 1), 3),
        "total_cost_usd": round(sum(r["cost_usd"] or 0 for r in rows), 2),
        "mean_seconds": round(sum(r["ms"] or 0 for r in rows) / max(len(rows), 1) / 1000, 1),
        "rows": rows,
    }


def main() -> None:
    """Run one blind set once, or score its finished cases."""
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["run", "score"])
    ap.add_argument("work")
    ap.add_argument(
        "--set-dir", dest="set_dir", required=True, help="blind-set folder (holds cases/ and answer-key.json)"
    )
    ap.add_argument(
        "--set",
        dest="set_id",
        default="2",
        help="blind set label: '2' keeps its three scope files (default 2)",
    )
    ap.add_argument("--repo", default=CHECKOUT, help="module repository under --root (default psf/requests)")
    ap.add_argument("--root", required=True, help="folder holding the module repository")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--budget", default="4")
    a = ap.parse_args()
    work, root, set_dir = Path(a.work), Path(a.root), Path(a.set_dir)
    if a.stage == "run":
        (work / "cases").mkdir(parents=True, exist_ok=True)
        (work / "bases").mkdir(exist_ok=True)
        cases = sorted((set_dir / "cases").iterdir())
        files: dict[str, set[str]] = {}
        for c in cases:
            rev = (c / "base.txt").read_text().strip()
            files.setdefault(rev, set()).update(scope(c, a.set_id))
        for rev, paths in files.items():
            make_base(root / a.repo, rev, work / "bases" / rev[:8], sorted(paths))
        with ThreadPoolExecutor(a.workers) as pool:
            list(pool.map(lambda c: run_case(work, root, c, a.budget, a.repo, a.set_id), cases))
    else:
        print(json.dumps(score(work, set_dir), indent=1))


if __name__ == "__main__":
    main()
