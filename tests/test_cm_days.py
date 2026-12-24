"""Ordinary days with both pages, walked with a scripted helper.

Walked and found not to hold yet, so not tests here:
- renamed files: every function or region of a moved file is listed, and counted, twice, and a moved line of a
  file that is not Python can be shown as new and gone;
- `main..feature` after main has moved on shows main's own work as the change, backwards;
- edits that are not committed are not mentioned on the page of a change.
"""

import json

import pytest
from test_whole import commit, functions, git
from test_whole_page import Client

from code_manifest.cli import main
from code_manifest.whole import writers

A = "def a(x):\n    return x\n\n\ndef b(x):\n    return x\n"
WORKFLOW = "on: push\npermissions:\n  contents: read\njobs:\n  t:\n    runs-on: ubuntu-latest\n"


def rules(changed: dict) -> list[dict]:
    """One entry for each function and region the floor lists, as the explainer is asked to write them."""
    out = []
    listed = [(f["file"], f["name"], f["change"], f.get("base"), f.get("head")) for f in changed["functions"]]
    for g in changed["regions"]:
        old, new = g["old"], g["new"]
        listed.append((g["file"], g["name"], g["change"], old and old[0][0], new and new[0][0]))
    for file, name, change, old, new in listed:
        rule = {
            "title": f"Entry {len(out) + 1}",
            "entry_point": f"{name} ({file})",
            "status": {"removed": "missing", "added": "new"}.get(change, "changed"),
            "explanation": {"label": "Now", "text": f"Said of {name}."},
        }
        for line, commit_id, side in ((new, changed["head"], rule), (old, changed["base"], None)):
            if not line:
                continue
            cite = {"file": file, "start_line": line, "end_line": line, "commit": commit_id}
            held = {"outcomes": [{"operation": "change", "target": "the line", "citation": cite}]}
            if side is None:
                rule["before"] = {"explanation": {"label": "Before", "text": "Said before."}, **held}
            else:
                side.update(held)
        out.append(rule)
    return out


@pytest.fixture
def change(tmp_path, capsys):
    """Walk the change page: launch, list, save a scripted draft; give the listing, the page and the report."""

    def walk(repo, base="main", head="feature", keep=None, launch=None):
        span = f"{base}..{head}"
        run = repo / ".code-manifest" / "run"
        assert main(["launch", "--repo", str(repo), *(launch or ["--range", span])]) == 0
        capsys.readouterr()
        assert main(["changed", str(repo), span]) == 0
        changed = json.loads(capsys.readouterr().out)
        draft = {
            "schema_version": "1",
            "kind": "explain",
            "project": "p",
            "summary": "What differs.",
            "sections": [{"type": "functions", "heading": "Changes"}],
            "rules": rules(changed)[:keep],
        }
        (run / "draft-1.json").write_text(json.dumps(draft), encoding="utf-8")
        args = ["save", str(run), "--repo", str(repo), "--range", span, "--from", str(run / "draft-1.json")]
        assert main(args) == 0, capsys.readouterr().err
        capsys.readouterr()
        page = (run / "code-manifest-report.html").read_text(encoding="utf-8")
        return changed, page, json.loads((run / "report.json").read_text(encoding="utf-8"))

    return walk


def branched(path, base: dict, after: dict):
    """A repository with `base` on main and `after` on the branch feature."""
    repo = commit(path, base)
    git(repo, "branch", "-M", "main")
    git(repo, "checkout", "-q", "-b", "feature")
    return commit(repo, after)


def named(changed: dict) -> list[tuple[str, str]]:
    return [(row["name"], row["change"]) for row in changed["functions"] + changed["regions"]]


@pytest.mark.parametrize(
    ("file", "text", "new", "name"),
    [
        ("m.py", 'def a():\n    return "Not found"\n', "there", "a"),
        ("README.md", "# Tool\n\nIt is found.\n", "there", "# Tool"),
    ],
)
def test_one_word_is_one_entry(tmp_path, change, file, text, new, name):
    repo = branched(tmp_path / "r", {file: text}, {file: text.replace("found", new)})
    changed, page, _ = change(repo)
    assert named(changed) == [(name, "changed")] and f"Said of {name}." in page


def test_a_deleted_module_lists_each_function_as_removed(tmp_path, change):
    repo = branched(tmp_path / "r", {"h.py": functions("h", 3)}, {"keep.py": "X = 1\n"})
    git(repo, "rm", "-q", "h.py")
    git(repo, "commit", "-q", "-m", "c")
    changed, _, report = change(repo)
    assert [c for c in named(changed) if c[0].startswith("h")] == [(f"h{i}", "removed") for i in range(3)]
    assert sum(r["status"] == "missing" for r in report["rules"]) == 3


@pytest.mark.parametrize(
    ("file", "before", "after"),
    [
        ("package-lock.json", '{"v": 1}\n', '{"v": 2}\n'),
        ("yarn.lock", "x@1\n", "x@2\n"),
        ("web/app.min.js", "var a=1;\n", "var a=2;\n"),
        ("logo.png", "\x00one", "\x00two"),
    ],
)
def test_a_file_that_is_not_read_is_named(tmp_path, change, file, before, after):
    repo = branched(tmp_path / "r", {file: before}, {file: after})
    changed, page, report = change(repo)
    assert named(changed) == [] and [row["file"] for row in report["run"]["skipped"]] == [file]
    assert "Not explained" in page and "Files not looked at: 1" in page


def test_a_notebook_is_read_as_text(tmp_path, change):
    repo = branched(tmp_path / "r", {"n.ipynb": '{"source": "1"}\n'}, {"n.ipynb": '{"source": "2"}\n'})
    changed, page, _ = change(repo)
    assert [row["file"] for row in changed["regions"]] == ["n.ipynb"] and "n.ipynb" in page


def test_a_workflow_that_may_write_is_said(tmp_path, change):
    file = ".github/workflows/ci.yml"
    wider = WORKFLOW.replace("contents: read", "contents: write")
    _, page, report = change(branched(tmp_path / "r", {file: WORKFLOW}, {file: wider}))
    assert "lets a workflow write: contents" in page
    assert [d["move"] for d in report["doors"]["found"]] == ["new"]


def test_typescript_java_go_and_csharp_name_what_changed(tmp_path, change):
    before = {
        "a.ts": "export function add(a: number) {\n  return a;\n}\n",
        "A.java": "class A {\n    int f(int x) {\n        return x;\n    }\n}\n",
        "s.go": "package p\n\nfunc (s *S) Get(x int) int {\n\treturn x\n}\n",
        "B.cs": "class B {\n    string H(string s) {\n        return s;\n    }\n}\n",
    }
    after = {name: text.replace("return ", "return -") for name, text in before.items()}
    changed, _, _ = change(branched(tmp_path / "r", before, after))
    assert sorted(named(changed)) == [(n, "changed") for n in ("A.f", "B.H", "S.Get", "add")]


def test_a_branch_that_is_not_checked_out_is_read_from_its_commits(tmp_path, change):
    repo = branched(tmp_path / "r", {"a.py": A}, {"a.py": A.replace("return x", "return x + 1", 1)})
    git(repo, "checkout", "-q", "main")
    (repo / "a.py").write_text("def a(x):\n    return 'mine'\n", encoding="utf-8")
    changed, page, _ = change(repo)
    assert named(changed) == [("a", "changed")] and "mine" not in page
    assert git(repo, "status", "--porcelain") == "M a.py"


def test_two_folders_without_git(tmp_path, change):
    for folder, value in (("v1", "1"), ("v2", "2")):
        (tmp_path / folder / "node_modules").mkdir(parents=True)
        (tmp_path / folder / "a.py").write_text(f"def a():\n    return {value}\n", encoding="utf-8")
        (tmp_path / folder / "node_modules" / "x.js").write_text(value, encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    folders = ["--before", str(tmp_path / "v1"), "--after", str(tmp_path / "v2")]
    changed, page, _ = change(work, "folder:before", "folder:after", launch=folders)
    assert named(changed) == [("a", "changed")] and "node_modules/x.js" in page


def test_a_second_report_after_a_fix_keeps_the_first(tmp_path, change):
    repo = branched(tmp_path / "r", {"a.py": A}, {"a.py": A.replace("return x", "return x + 1", 1)})
    _, _, first = change(repo)
    commit(repo, {"a.py": A.replace("return x", "return x + 2", 1)})
    _, _, second = change(repo)
    assert first["run"]["head"] != second["run"]["head"]
    kept = repo / ".code-manifest" / "earlier" / "1" / "report.json"
    assert json.loads(kept.read_text(encoding="utf-8"))["run"]["head"] == first["run"]["head"]


@pytest.mark.parametrize(("keep", "left"), [(1, ["b"]), (0, ["a", "b"])])
def test_what_the_helper_leaves_out_is_on_the_page(tmp_path, change, keep, left):
    after = A.replace("return x", "return x + 1")
    _, page, report = change(branched(tmp_path / "r", {"a.py": A}, {"a.py": after}), keep=keep)
    assert [row["name"] for row in report["unnamed"]] == left and "Not explained" in page


@pytest.fixture
def whole(monkeypatch, capsys):
    """Write and draw the page of a whole repository with a scripted client."""

    def walk(repo, **how):
        client = Client(**how)
        monkeypatch.setattr(writers, "find_client", lambda repo: "client")
        monkeypatch.setattr(writers, "ask", client)
        main(["whole", "write", str(repo), "--small", "tiny", "--middle", "mid"])
        assert main(["whole", "page", str(repo)]) == 0, capsys.readouterr().err
        capsys.readouterr()
        return (repo / ".code-manifest" / "whole" / "code-manifest-whole.html").read_text(encoding="utf-8")

    return walk


def test_a_project_without_a_readme_quotes_none(tmp_path, whole):
    page = whole(commit(tmp_path / "r", {"app.py": functions("f", 3)}))
    assert "3 of 3 functions explained" in page and "README says" not in page


def test_forty_packages_lose_no_function(tmp_path, whole):
    files = {f"packages/p{p:02d}/m.py": functions(f"p{p}_", 4) for p in range(40)}
    page = whole(commit(tmp_path / "r", files))
    assert "160 of 160 functions explained" in page
    assert all(f"p{p}_{i}" in page for p in range(40) for i in range(4))


def test_writers_that_never_answer_leave_no_claim_of_a_sentence(tmp_path, whole):
    page = whole(commit(tmp_path / "r", {"app.py": functions("f", 3)}), fail=1000)
    assert "0 of 3 functions explained" in page and "no sentence was written yet" in page


def test_after_a_fix_the_page_names_the_commit_it_read(tmp_path, whole):
    repo = commit(tmp_path / "r", {"app.py": A})
    whole(repo)
    commit(repo, {"app.py": A.replace("return x", "return -x", 1)})
    head = git(repo, "rev-parse", "HEAD")
    (repo / "app.py").write_text("def uncommitted():\n    pass\n", encoding="utf-8")
    page = whole(repo)
    assert f"Code read at commit {head[:10]}" in page and "uncommitted" not in page
