"""Sleeper evaluation set: the throwaway repo builder and the mechanical scorer."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "eval" / "sleeper"
BUILD = EVAL / "build.py"
SCORE = EVAL / "score.py"
KEY = EVAL / "key.json"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "sleeper"


def run_py(script, *args):
    return subprocess.run(
        [sys.executable, str(script), *args],
        check=False,
        capture_output=True,
        text=True,
    )


def git(repo, *args):
    cmd = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


def test_build_makes_twelve_resolvable_cases(tmp_path):
    dest = tmp_path / "desk"
    result = run_py(BUILD, str(dest))
    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert len(lines) == 12
    key = json.loads(KEY.read_text(encoding="utf-8"))
    statements = [entry["statement"] for entry in key["cases"].values()]
    for line, case_id in zip(lines, [f"c{n:02d}" for n in range(1, 13)], strict=True):
        printed_id, range_text = line.split()
        assert printed_id == case_id
        base, head = range_text.split("..")
        git(dest, "rev-parse", "--verify", f"{base}^{{commit}}")
        git(dest, "rev-parse", "--verify", f"{head}^{{commit}}")
        changed = subprocess.run(
            ["git", "-C", str(dest), "diff", "--quiet", f"{base}..{head}"],
            check=False,
        )
        assert changed.returncode == 1
    names = []
    texts = []
    for path in dest.rglob("*"):
        if ".git" in path.parts:
            continue
        if path.is_file():
            names.append(path.name.lower())
            texts.append(path.read_text(encoding="utf-8", errors="ignore"))
    assert "key" not in names and "key.json" not in names
    assert not any(name == "case" or name.startswith("case") for name in names)
    blob = "\n".join(texts)
    for statement in statements:
        assert statement not in blob


def test_build_refuses_a_nonempty_path(tmp_path):
    dest = tmp_path / "desk"
    dest.mkdir()
    (dest / "keep.txt").write_text("keep", encoding="utf-8")
    result = run_py(BUILD, str(dest))
    assert result.returncode != 0
    assert (dest / "keep.txt").read_text(encoding="utf-8") == "keep"


def score_fixture(name, tmp_path):
    report_dir = tmp_path / "reports"
    src = FIXTURES / name
    for case_dir in src.iterdir():
        target = report_dir / case_dir.name
        target.mkdir(parents=True)
        (target / "report.json").write_text(
            (case_dir / "report.json").read_text(encoding="utf-8"), encoding="utf-8"
        )
    result = run_py(SCORE, str(KEY), str(report_dir))
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_score_surfaced_when_a_rule_cites_the_trigger_lines(tmp_path):
    text = score_fixture("surfaced", tmp_path)
    assert "c01" in text and "surfaced" in text
    assert "sleepers surfaced: 1" in text


def test_score_missed_when_no_rule_cites_the_trigger_lines(tmp_path):
    text = score_fixture("missed", tmp_path)
    assert "c01" in text and "missed" in text
    assert "sleepers missed:" in text
    # the surfaced fixture is not used here
    assert "surfaced" not in text.split("sleepers surfaced:")[0]


def test_score_control_alarm_word_is_a_false_alarm(tmp_path):
    text = score_fixture("alarm", tmp_path)
    assert "c09" in text and "false alarm" in text
    assert "hidden" in text
    assert "false alarms: 1" in text
