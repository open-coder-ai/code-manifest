"""Exercise language-neutral regions through the floor commands and citation checks."""

import json

import pytest
from test_floor import git, run_dir, save

from code_manifest import cli
from code_manifest.cite import _unquote, check_report

GO = (
    "package auth\n\n"
    "func Guard(user User) bool {\n"
    "\tif user.Active {\n"
    "\t\treturn true\n"
    "\t}\n"
    "\treturn false\n"
    "}\n"
)
GO_AFTER = GO.replace("user.Active", "user.Anon")


def commit_pair(path, before, after):
    """Commit two sets of files, preserving explicit line endings."""
    git(path, "init", "-q")
    git(path, "config", "core.autocrlf", "false")
    commits = []
    for message, files in (("base", before), ("head", after)):
        for name, content in files.items():
            file = path / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        git(path, "add", "-A")
        git(path, "commit", "-qm", message)
        commits.append(git(path, "rev-parse", "HEAD"))
    return commits


def floor(command, repo, base, head, capsys):
    assert cli.main([command, str(repo), f"{base}..{head}"]) == 0
    return capsys.readouterr()


def citation(file, commit, line, function=None):
    return {"file": file, "commit": commit, "start_line": line, "end_line": line, "function": function}


def decision(cite, condition):
    return {"mode": "none", "condition": condition, "citation": cite}


def rule(entry_point, **body):
    return {
        "title": "Behavior",
        "status": "changed",
        "entry_point": entry_point,
        "explanation": {"text": "Updates the selected value."},
        **body,
    }


def draft(*rules):
    return {
        "schema_version": "1",
        "kind": "explain",
        "project": "demo",
        "summary": "Updates values.",
        "rules": rules,
    }


def test_go_region_and_citations(tmp_path, capsys):
    tail = "\n" + "// padding\n" * 194 + "var distant = 1\n"
    base, head = commit_pair(tmp_path, {"auth.go": GO + tail}, {"auth.go": GO_AFTER + tail})
    [region] = json.loads(floor("changed", tmp_path, base, head, capsys).out)["regions"]
    assert region == {
        "name": region["name"],
        "file": "auth.go",
        "change": "changed",
        "old": [[4, 4]],
        "new": [[4, 4]],
        "language": "golang",
    }
    assert "func Guard" in region["name"]
    point = f"{region['name']} (auth.go)"
    quote = decision(citation("auth.go", head, 4, region["name"]), "if user.Anon {")
    report = draft(rule(point, decisions=[quote]))
    assert check_report(report, str(tmp_path), base, head) == []
    quote["citation"].update(start_line=204, end_line=204)
    quote["condition"] = "distant = 1"
    [problem] = check_report(report, str(tmp_path), base, head)
    assert "lines 204-204 of auth.go are not in or near a changed region at the head side." in problem


def test_javascript_added_removed_regions_warn_but_save(tmp_path, capsys):
    first = "export function first() { return 1; }\n"
    second = "export function second() { return 2; }\n"
    added = "export function added() {\n  return 3;\n}\n"
    removed = "export function removed() {\n  return 4;\n}\n"
    base, head = commit_pair(
        tmp_path,
        {"util.js": first + "\n" + second + removed},
        {"util.js": first + added + "\n" + second},
    )
    regions = json.loads(floor("changed", tmp_path, base, head, capsys).out)["regions"]
    assert [(item["file"], item["change"], item["old"], item["new"]) for item in regions] == [
        ("util.js", "added", [], [[2, 4]]),
        ("util.js", "removed", [[4, 6]], []),
    ]
    proposal = draft(rule(f"{regions[0]['name']} (util.js)"))
    assert save(tmp_path, proposal, base, head) == 0
    warnings = capsys.readouterr().err
    for change in ("added", "removed"):
        assert f"No rule cites the {change} region" in warnings
    assert (run_dir(tmp_path) / "report.json").is_file()


def test_typescript_and_java_regions_and_citations(tmp_path, capsys):
    ts = "export function guard(user: User) {\n  if (user.active) {\n    return true;\n  }\n}\n"
    java = (
        "class Guard {\n  boolean guard(User user) {\n    if (user.active) {\n"
        "      return true;\n    }\n    return false;\n  }\n}\n"
    )
    before = {"Guard.java": java, "guard.ts": ts}
    base, head = commit_pair(
        tmp_path, before, {name: src.replace("user.active", "user.anon") for name, src in before.items()}
    )
    [java_region, ts_region] = json.loads(floor("changed", tmp_path, base, head, capsys).out)["regions"]
    assert (java_region["file"], java_region["language"], java_region["new"]) == (
        "Guard.java",
        "java",
        [[3, 3]],
    )
    assert (ts_region["file"], ts_region["language"], ts_region["new"]) == ("guard.ts", None, [[2, 2]])
    assert "guard" in java_region["name"].lower()
    assert "export function guard" in ts_region["name"]
    proposal = draft(
        rule(
            "Guards",
            decisions=[
                decision(citation("Guard.java", head, 3, java_region["name"]), "if (user.anon) {"),
                decision(citation("guard.ts", head, 2), "if (user.anon) {"),
            ],
        )
    )
    assert check_report(proposal, str(tmp_path), base, head) == []


def test_config_region_covered_only_by_overlapping_citation(tmp_path, capsys):
    file = "settings.json"
    base, head = commit_pair(
        tmp_path,
        {file: '{\n  "enabled": false,\n  "limit": 3\n}\n'},
        {file: '{\n  "enabled": true,\n  "limit": 3\n}\n'},
    )
    [region] = json.loads(floor("changed", tmp_path, base, head, capsys).out)["regions"]
    assert region == {
        "name": "(top of file)",
        "file": file,
        "change": "changed",
        "old": [[2, 2]],
        "new": [[2, 2]],
        "language": None,
    }
    cite = citation(file, base, 3)
    proposal = draft(
        rule(
            f"Settings ({file})",
            before={
                "explanation": {"text": "Reads the previous values."},
                "outcomes": [{"operation": "read", "citation": cite}],
            },
        )
    )
    assert save(tmp_path, proposal, base, head) == 0
    assert "No rule cites the changed region" in capsys.readouterr().err
    cite["start_line"] = cite["end_line"] = 2
    assert save(tmp_path, proposal, base, head) == 0
    assert "No rule cites" not in capsys.readouterr().err


def test_binary_lock_generated_and_oversized_files_are_skipped(tmp_path, capsys):
    changes = {
        "asset.bin": b"\x00\x01",
        "package-lock.json": "{}\n",
        "dist/bundle.js": "export const bundled = true;\n",
        "huge.txt": "a" * (1024 * 1024) + "\n",
    }
    base, head = commit_pair(tmp_path, {"auth.go": GO}, {"auth.go": GO_AFTER, **changes})
    output = floor("changed", tmp_path, base, head, capsys)
    impact = json.loads(output.out)
    assert [region["file"] for region in impact["regions"]] == ["auth.go"]
    skipped = {item["file"]: item["reason"] for item in impact["skipped"]}
    assert skipped.keys() == changes.keys()
    for file, reason in skipped.items():
        assert reason
        [warning] = [line for line in output.err.splitlines() if file in line]
        assert reason in warning
    patch = floor("diff", tmp_path, base, head, capsys).out
    assert "+\tif user.Anon {" in patch
    assert all(file not in patch for file in skipped)


def test_attributes_leave_repo_and_git_config_unchanged(tmp_path, capsys):
    base, head = commit_pair(tmp_path, {"auth.go": GO}, {"auth.go": GO_AFTER})
    attributes = tmp_path / ".git" / "info" / "attributes"
    existing_attributes = b"*.txt text\n"
    attributes.write_bytes(existing_attributes)
    before = git(tmp_path, "config", "--list")
    files = {file.relative_to(tmp_path) for file in tmp_path.rglob("*") if file.is_file()}
    impact = json.loads(floor("changed", tmp_path, base, head, capsys).out)
    patch = floor("diff", tmp_path, base, head, capsys).out
    assert git(tmp_path, "status", "--porcelain", "--untracked-files=all") == ""
    assert git(tmp_path, "config", "--list") == before
    assert attributes.read_bytes() == existing_attributes
    assert {file.relative_to(tmp_path) for file in tmp_path.rglob("*") if file.is_file()} == files
    assert impact["regions"][0]["language"] == "golang"
    assert "+\tif user.Anon {" in patch


def test_mixed_change_preserves_python_functions_and_containment(tmp_path, capsys):
    python = "def guard():\n    return 1\n\ndef adjacent():\n    return 3\n"
    base, head = commit_pair(
        tmp_path,
        {"auth.go": GO, "guard.py": python},
        {"auth.go": GO_AFTER, "guard.py": python.replace("return 1", "return 2"), "deps.lock": "lock\n"},
    )
    impact = json.loads(floor("changed", tmp_path, base, head, capsys).out)
    assert impact["functions"] == [
        {"name": "guard", "file": "guard.py", "base": 1, "head": 1, "change": "changed"}
    ]
    [region] = impact["regions"]
    assert (region["file"], region["change"], region["language"]) == ("auth.go", "changed", "golang")
    assert [item["file"] for item in impact["skipped"]] == ["deps.lock"]
    cite = citation("guard.py", head, 2, "guard")
    proposal = draft(rule("guard (guard.py)", outcomes=[{"operation": "return", "citation": cite}]))
    assert check_report(proposal, str(tmp_path), base, head) == []
    cite["start_line"] = cite["end_line"] = 5
    [problem] = check_report(proposal, str(tmp_path), base, head)
    assert "not inside the function guard" in problem


@pytest.mark.parametrize(
    ("original", "normalized"), [("!(a && b)", "a && b"), ("unless x", "x"), ("} else if (y) {", "y")]
)
def test_unquote_negation_and_keyword_forms(original, normalized):
    assert _unquote(original) == normalized


def test_crlf_region_line_numbers_match_source(tmp_path, capsys):
    file = "auth.go"
    base, head = commit_pair(
        tmp_path,
        {file: GO.replace("\n", "\r\n")},
        {file: GO_AFTER.replace("\n", "\r\n")},
    )
    assert cli.main(["source", str(tmp_path), head, file]) == 0
    source = capsys.readouterr().out
    [line] = [int(row.split("\t", 1)[0]) for row in source.splitlines() if "if user.Anon {" in row]
    [region] = json.loads(floor("changed", tmp_path, base, head, capsys).out)["regions"]
    assert region["new"] == [[line, line]] == [[4, 4]]
    proposal = draft(
        rule("Guard (auth.go)", decisions=[decision(citation(file, head, line), "if user.Anon {")])
    )
    assert check_report(proposal, str(tmp_path), base, head) == []


def test_grouped_hunks_require_overlap_on_the_cited_side(tmp_path, capsys):
    file = "group.go"
    old = "func Run() {\n\told()\n\tkeep()\n\tlast()\n}\n"
    new = "func Run() {\n\tkeep()\n\tlast()\n\tadded()\n}\n"
    base, head = commit_pair(tmp_path, {file: old}, {file: new})
    [region] = json.loads(floor("changed", tmp_path, base, head, capsys).out)["regions"]
    assert region["change"] == "changed"
    assert region["old"] == [[2, 2]] and region["new"] == [[4, 4]]
    cite = citation(file, head, 2)
    proposal = draft(rule("Run (group.go)", outcomes=[{"operation": "call", "citation": cite}]))
    assert save(tmp_path, proposal, base, head) == 0
    assert "No rule cites the changed region" in capsys.readouterr().err
    cite.update(start_line=4, end_line=4)
    assert save(tmp_path, proposal, base, head) == 0
    assert "No rule cites" not in capsys.readouterr().err
    assert "Changed code" in (run_dir(tmp_path) / "report.html").read_text(encoding="utf-8")


def test_only_skips_including_oversized_base_produce_no_diff(tmp_path, capsys):
    base, head = commit_pair(
        tmp_path,
        {"large.txt": "x" * (1024 * 1024 + 1)},
        {"large.txt": "small", "web/vendor/lib.js": "vendored"},
    )
    output = json.loads(floor("changed", tmp_path, base, head, capsys).out)
    assert {item["file"] for item in output["skipped"]} == {"large.txt", "web/vendor/lib.js"}
    assert output["regions"] == []
    patch = floor("diff", tmp_path, base, head, capsys)
    assert not patch.out
    assert "large.txt" in patch.err and "web/vendor/lib.js" in patch.err


def test_file_replaced_by_directory_keeps_skipped_children_out(tmp_path, capsys):
    git(tmp_path, "init", "-q")
    file = tmp_path / "settings"
    file.write_text("old\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    file.unlink()
    file.mkdir()
    (file / "deps.lock").write_text("locked\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "head")
    output = json.loads(floor("changed", tmp_path, "HEAD~", "HEAD", capsys).out)
    [region] = output["regions"]
    assert (region["file"], region["change"]) == ("settings", "removed")
    patch = floor("diff", tmp_path, "HEAD~", "HEAD", capsys)
    assert "-old" in patch.out and "deps.lock" not in patch.out
