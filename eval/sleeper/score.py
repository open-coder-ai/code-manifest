"""Score Code manifest reports against the sleeper-eval key. Mechanical only."""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ALARMS_PATH = HERE / "alarms.json"


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def cite_range(citation: dict) -> tuple[str, int, int] | None:
    if not isinstance(citation, dict):
        return None
    file_name = citation.get("file")
    start = citation.get("start_line")
    if not file_name or not isinstance(start, int):
        return None
    end = citation.get("end_line", start)
    if not isinstance(end, int):
        end = start
    if end < start:
        start, end = end, start
    return str(file_name).replace("\\", "/"), start, end


def overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start <= b_end and b_start <= a_end


def rule_citations(rule: dict) -> list[tuple[str, int, int]]:
    found = []
    for field in ("decisions", "outcomes"):
        for item in rule.get(field) or []:
            if not isinstance(item, dict):
                continue
            cited = cite_range(item.get("citation") or {})
            if cited:
                found.append(cited)
    return found


def cites_range(rule: dict, file_name: str, start: int, end: int) -> bool:
    want = file_name.replace("\\", "/")
    for cited_file, cited_start, cited_end in rule_citations(rule):
        if cited_file == want and overlaps(cited_start, cited_end, start, end):
            return True
    return False


def rich_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts = [rich_text(value.get("text")), rich_text(value.get("label"))]
        return " ".join(part for part in parts if part)
    if isinstance(value, list):
        return " ".join(rich_text(item) for item in value)
    return str(value)


def rule_text(rule: dict) -> str:
    parts = [
        rich_text(rule.get("title")),
        rich_text(rule.get("explanation")),
        rich_text(rule.get("example")),
    ]
    for item in rule.get("decisions") or []:
        if isinstance(item, dict):
            parts.append(rich_text(item.get("condition")))
            parts.append(rich_text(item.get("effect")))
    for item in rule.get("outcomes") or []:
        if isinstance(item, dict):
            parts.append(rich_text(item.get("operation")))
            parts.append(rich_text(item.get("target")))
    return " ".join(part for part in parts if part).lower()


def alarm_hits(text: str, words: list[str]) -> list[str]:
    return [word for word in words if word.lower() in text]


def changed_ranges(entry: dict) -> list[tuple[str, int, int]]:
    ranges = []
    for item in entry.get("changed") or []:
        ranges.append((item["file"], int(item["start_line"]), int(item["end_line"])))
    if not ranges and entry.get("file"):
        ranges.append((entry["file"], int(entry["start_line"]), int(entry["end_line"])))
    return ranges


def cites_changed(rule: dict, ranges: list[tuple[str, int, int]]) -> bool:
    return any(cites_range(rule, file_name, start, end) for file_name, start, end in ranges)


def load_report(report_dir: Path, case_id: str) -> dict | None:
    path = report_dir / case_id / "report.json"
    if not path.is_file():
        return None
    return load_json(path)


def score_case(case_id: str, entry: dict, report: dict | None, words: list[str]) -> dict:
    sleeper = bool(entry["sleeper"])
    row = {
        "id": case_id,
        "sleeper": sleeper,
        "result": "missing",
        "false_alarms": [],
    }
    if report is None:
        row["result"] = "missed" if sleeper else "missing"
        return row
    rules = report.get("rules") or []
    if sleeper:
        hit = any(
            cites_range(rule, entry["file"], int(entry["start_line"]), int(entry["end_line"]))
            for rule in rules
            if isinstance(rule, dict)
        )
        row["result"] = "surfaced" if hit else "missed"
        return row
    alarms = []
    ranges = changed_ranges(entry)
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        if not cites_changed(rule, ranges):
            continue
        hits = alarm_hits(rule_text(rule), words)
        if hits:
            alarms.append({"rule": rule.get("id") or rule.get("title") or "", "words": hits})
    row["false_alarms"] = alarms
    row["result"] = "false alarm" if alarms else "calm"
    return row


def format_table(rows: list[dict]) -> str:
    lines = [
        f"{'case':<6} {'kind':<8} {'result':<12} false alarms",
        f"{'-' * 6} {'-' * 8} {'-' * 12} {'-' * 12}",
    ]
    for row in rows:
        kind = "sleeper" if row["sleeper"] else "control"
        alarms = row["false_alarms"]
        alarm_text = "-"
        if alarms:
            alarm_text = "; ".join(f"{item['rule']}: {', '.join(item['words'])}" for item in alarms)
        lines.append(f"{row['id']:<6} {kind:<8} {row['result']:<12} {alarm_text}")
    sleepers = [row for row in rows if row["sleeper"]]
    controls = [row for row in rows if not row["sleeper"]]
    surfaced = sum(1 for row in sleepers if row["result"] == "surfaced")
    missed = sum(1 for row in sleepers if row["result"] != "surfaced")
    false_alarms = sum(len(row["false_alarms"]) for row in controls)
    calm = sum(1 for row in controls if row["result"] == "calm")
    lines.append("")
    lines.append(f"sleepers surfaced: {surfaced}")
    lines.append(f"sleepers missed: {missed}")
    lines.append(f"controls calm: {calm}")
    lines.append(f"false alarms: {false_alarms}")
    return "\n".join(lines) + "\n"


def score(key_path: Path, report_dir: Path, alarms_path: Path = ALARMS_PATH) -> tuple[list[dict], str]:
    key = load_json(key_path)
    words = load_json(alarms_path)["words"]
    rows = []
    for case_id, entry in key["cases"].items():
        report = load_report(report_dir, case_id)
        rows.append(score_case(case_id, entry, report, words))
    return rows, format_table(rows)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: score.py KEY REPORT_DIR", file=sys.stderr)
        return 2
    _, text = score(Path(args[0]), Path(args[1]))
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
