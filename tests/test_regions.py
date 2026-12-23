"""Exercise language-neutral regions through the floor commands and citation checks."""

import json
import subprocess

import pytest
from test_floor import git, run_dir, save

from code_manifest import changes, cli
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
    assert region["name"] == "Guard"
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
    assert ts_region["name"] == "guard"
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
        "name": "line 2",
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


def test_gitattributes_ndiff_skips_text_file_with_named_reason(tmp_path, capsys):
    before = "export function n() { return 1; }\n"
    after = "export function n() { return 2; }\n"
    attrs = "app.js -diff\n"
    base, head = commit_pair(
        tmp_path,
        {"app.js": before, ".gitattributes": attrs},
        {"app.js": after, ".gitattributes": attrs},
    )
    output = floor("changed", tmp_path, base, head, capsys)
    impact = json.loads(output.out)
    assert impact["regions"] == []
    assert impact["skipped"] == [{"file": "app.js", "reason": "marked binary by .gitattributes"}]
    assert "Skipped app.js (marked binary by .gitattributes)." in output.err


def test_nul_bytes_still_skip_as_binary(tmp_path, capsys):
    base, head = commit_pair(
        tmp_path,
        {"blob.bin": b"head\x00tail"},
        {"blob.bin": b"head\x00next"},
    )
    output = floor("changed", tmp_path, base, head, capsys)
    impact = json.loads(output.out)
    assert impact["regions"] == []
    assert impact["skipped"] == [{"file": "blob.bin", "reason": "binary"}]
    assert "Skipped blob.bin (binary)." in output.err


def test_large_gitattributes_binary_skips_as_binary(tmp_path, capsys):
    blob = b"\x00" + b"x" * (5 * 1024 * 1024)
    attrs = "asset.bin binary\n"
    base, head = commit_pair(
        tmp_path,
        {"asset.bin": blob, ".gitattributes": attrs},
        {"asset.bin": blob + b"y", ".gitattributes": attrs},
    )
    output = floor("changed", tmp_path, base, head, capsys)
    impact = json.loads(output.out)
    assert impact["regions"] == []
    assert impact["skipped"] == [{"file": "asset.bin", "reason": "binary"}]
    assert "Skipped asset.bin (binary)." in output.err


def test_submodule_commit_change_is_skipped(tmp_path, capsys, monkeypatch):
    lib = tmp_path / "lib"
    parent = tmp_path / "parent"
    lib.mkdir()
    parent.mkdir()
    git(lib, "init", "-q")
    (lib / "readme.txt").write_text("one\n")
    git(lib, "add", "-A")
    git(lib, "commit", "-qm", "one")
    git(parent, "init", "-q")
    subprocess.run(
        [
            "git",
            "-C",
            str(parent),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            "-c",
            "protocol.file.allow=always",
            "submodule",
            "add",
            lib.resolve().as_posix(),
            "vendor",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    git(parent, "commit", "-qm", "base")
    base = git(parent, "rev-parse", "HEAD")
    vendor = parent / "vendor"
    (vendor / "readme.txt").write_text("two\n")
    git(vendor, "add", "-A")
    git(vendor, "commit", "-qm", "two")
    git(parent, "add", "vendor")
    git(parent, "commit", "-qm", "head")
    head = git(parent, "rev-parse", "HEAD")
    submodule_oids = {
        git(parent, "rev-parse", "HEAD~1:vendor"),
        git(parent, "rev-parse", "HEAD:vendor"),
    }
    seen = []
    real_popen = subprocess.Popen
    real_run = subprocess.run

    def track_popen(cmd, *args, **kwargs):
        seen.append(cmd)
        return real_popen(cmd, *args, **kwargs)

    def track_run(cmd, *args, **kwargs):
        seen.append(cmd)
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", track_popen)
    monkeypatch.setattr(subprocess, "run", track_run)
    output = floor("changed", parent, base, head, capsys)
    impact = json.loads(output.out)
    assert impact["regions"] == []
    assert impact["skipped"] == [{"file": "vendor", "reason": "submodule"}]
    assert "Skipped vendor (submodule)." in output.err
    assert save(parent, draft(), base, head) == 0
    assert not any(
        "cat-file" in cmd and any(oid in cmd for oid in submodule_oids)
        for cmd in seen
        if isinstance(cmd, list)
    )


def test_range_that_adds_gitattributes_warns_and_lists_the_file(tmp_path, capsys):
    js = "export function n() { return 1; }\n"
    base, head = commit_pair(
        tmp_path,
        {"app.js": js},
        {"app.js": js, ".gitattributes": "app.js -diff\n"},
    )
    output = floor("changed", tmp_path, base, head, capsys)
    impact = json.loads(output.out)
    assert "The range changes .gitattributes; files it marks binary or -diff are not explained." in output.err
    assert any(region["file"] == ".gitattributes" for region in impact["regions"])
    assert impact["skipped"] == []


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
    assert "Changed code" in (run_dir(tmp_path) / "code-manifest-report.html").read_text(encoding="utf-8")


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


def test_python_functions_ignore_generated_and_vendor_skip_patterns(tmp_path, capsys):
    files = ("vendor/auth.py", "generated/auth.py", "app.generated.py")
    before = "def check(u):\n    if u.ok:\n        return u\n"
    after = before.replace("if u.ok:", "if True:")
    base, head = commit_pair(tmp_path, dict.fromkeys(files, before), dict.fromkeys(files, after))

    output = floor("changed", tmp_path, base, head, capsys)
    impact = json.loads(output.out)
    assert impact["functions"] == [
        {"name": "check", "file": file, "base": 1, "head": 1, "change": "changed"} for file in sorted(files)
    ]
    assert impact["regions"] == []
    assert impact["skipped"] == []
    assert output.err == ""


def test_python_functions_ignore_size_limit(tmp_path, capsys):
    file = "large.py"
    before = "def check(u):\n    if u.ok:\n        return u\n\n#" + "x" * (1024 * 1024) + "\n"
    after = before.replace("if u.ok:", "if True:")
    base, head = commit_pair(tmp_path, {file: before}, {file: after})

    output = floor("changed", tmp_path, base, head, capsys)
    impact = json.loads(output.out)
    assert impact["functions"] == [{"name": "check", "file": file, "base": 1, "head": 1, "change": "changed"}]
    assert impact["regions"] == []
    assert impact["skipped"] == []
    assert output.err == ""


def test_save_records_actual_skips_in_report(tmp_path, capsys):
    base, head = commit_pair(tmp_path, {"auth.go": GO}, {"auth.go": GO_AFTER, "deps.lock": "locked"})
    proposal = draft(rule("Guard (auth.go)"))
    proposal["run"] = {"id": "demo", "skipped": [{"file": "stale", "reason": "old"}]}
    assert save(tmp_path, proposal, base, head) == 0
    report = json.loads((run_dir(tmp_path) / "report.json").read_text(encoding="utf-8"))
    assert report["run"]["skipped"] == [{"file": "deps.lock", "reason": "matches *.lock"}]
    assert not cli.schema_problems(report)
    assert "entries explained" in capsys.readouterr().out
    assert cli.main(["show", str(run_dir(tmp_path))]) == 0
    page = (run_dir(tmp_path) / "code-manifest-report.html").read_text(encoding="utf-8")
    assert "Not explained" in page and "deps.lock" in page and "stale" not in page


@pytest.mark.parametrize("command", ["changed", "diff", "save"])
def test_empty_patch_for_selected_files_is_an_error(tmp_path, capsys, monkeypatch, command):
    base, head = commit_pair(tmp_path, {"auth.go": GO}, {"auth.go": GO_AFTER})
    real_git = changes.git

    def empty_patch(repo, *args):
        return real_git(repo, *args) if "--numstat" in args else ""

    monkeypatch.setattr(changes, "git", empty_patch)
    if command == "save":
        assert save(tmp_path, draft(rule("Guard (auth.go)")), base, head) == 1
        assert not (run_dir(tmp_path) / "report.json").exists()
    else:
        assert cli.main([command, str(tmp_path), f"{base}..{head}"]) == 1
    out, err = capsys.readouterr()
    assert not out and "git diff" in err and "auth.go" in err


@pytest.mark.parametrize("returncode", [0, 1])
def test_cat_file_failure_is_an_error(tmp_path, capsys, monkeypatch, returncode):
    base, head = commit_pair(tmp_path, {"auth.go": GO}, {"auth.go": GO_AFTER})
    real_run = subprocess.run

    def fail_sizes(cmd, **kwargs):
        if "cat-file" in cmd:
            oid = kwargs["input"].splitlines()[0]
            return subprocess.CompletedProcess(cmd, returncode, oid + b" missing\n", b"cannot read object")
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(subprocess, "run", fail_sizes)
    assert cli.main(["changed", str(tmp_path), f"{base}..{head}"]) == 1
    out, err = capsys.readouterr()
    assert not out and "git cat-file" in err
