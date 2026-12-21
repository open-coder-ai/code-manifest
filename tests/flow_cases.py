"""The hand-written flows of sleeper cases c05, c09 and c11, filled with a freshly built repo's commits."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES = ("c05", "c09", "c11")


def build(path: Path) -> dict[str, tuple[str, str]]:
    """Build the sleeper repo at path; (base, head) by case id."""
    spec = importlib.util.spec_from_file_location("sleeper_build", ROOT / "eval" / "sleeper" / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return {case: (base, head) for case, base, head in module.build(path)}


def flow_of(case: str, base: str, head: str) -> dict:
    """The case's flow with its commits filled in."""
    flow = json.loads((ROOT / "tests" / "fixtures" / "flow" / f"{case}.json").read_text(encoding="utf-8"))
    for side, commit in (("before", base), ("after", head)):
        for step in flow[side]:
            step["citation"]["commit"] = commit
    return flow


def baseline_report(case: str, base: str, head: str) -> dict:
    """The stored baseline report of a case, its citations moved to this build's commits."""
    path = ROOT / "eval" / "sleeper" / "results" / "baseline" / case / "report.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    old = (report["run"]["base"], report["run"]["head"])
    text = json.dumps(report).replace(old[0], base).replace(old[1], head)
    return json.loads(text)
