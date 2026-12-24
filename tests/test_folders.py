"""Two folders with no git project: the store, what it refuses and leaves out, and what a report says."""

import io
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import flow_cases
import pytest
from git_path_case import FILES, outputs
from test_floor import AFTER, BEFORE, git

from code_manifest import __version__, cli, folders
from code_manifest.ids import Store, resolve
from code_manifest.ids import git as ids_git

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "code-manifest"
NT = os.name == "nt"
RANGE = folders.RANGE
GOLDEN = ROOT / "tests" / "fixtures" / "git_path"


def write(root: Path, files: dict) -> Path:
    """Write files (text or bytes) under root and return it."""
    root.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        path = Path(long(root / name))
        os.makedirs(path.parent, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    return root


def long(path: Path) -> str:
    """A path Python can write on Windows however long it is."""
    return "\\\\?\\" + str(path.resolve()) if NT else str(path)


@pytest.fixture
def case(tmp_path, monkeypatch):
    """A working folder with v1 and v2 beside it; returns (work, v1, v2)."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    v1 = write(tmp_path / "v1", {"m.py": BEFORE, "same.txt": "s\n"})
    v2 = write(tmp_path / "v2", {"m.py": AFTER, "same.txt": "s\n"})
    return work, v1, v2


def launch(work, *args):
    return cli.main(["launch", "--repo", str(work), "--print", *[str(a) for a in args]])


def compare(work, v1, v2, *args):
    return launch(work, "--before", v1, "--after", v2, *args)


def changed(work, capsys) -> tuple[dict, str]:
    """The changed command of the folder comparison: its JSON and its warnings."""
    capsys.readouterr()
    assert cli.main(["changed", str(work), RANGE]) == 0
    out = capsys.readouterr()
    return json.loads(out.out), out.err


def names_in(found) -> set:
    return {r["file"] for r in found["regions"]} | {f["file"] for f in found["functions"]}


def test_two_folders_are_compared_without_a_git_project(case, capsys):
    """launch prints the folder prompt, changed lists the function and source reads either side."""
    work, v1, v2 = case
    assert compare(work, v1, v2, "--before-name", "r101", "--after-name", "r102") == 0
    out = capsys.readouterr()
    assert out.out.startswith(cli.launch_prompt(str(work), RANGE))
    assert f"Before, called r101: {v1.resolve()}" in out.out and str(v2.resolve()) in out.out
    assert "read 2 files in r101 and 2 in r102" in out.err
    found, _ = changed(work, capsys)
    assert [(f["name"], f["change"]) for f in found["functions"]] == [
        ("audit", "added"),
        ("guard", "changed"),
    ]
    for word, text in (("folder:before", BEFORE), ("folder:after", AFTER), (found["base"], BEFORE)):
        assert cli.main(["source", str(work), word, "m.py"]) == 0
        assert capsys.readouterr().out.splitlines()[1] == "2\t" + text.splitlines()[1]
    assert cli.main(["diff", str(work), RANGE]) == 0
    assert "+    if user.is_anonymous:" in capsys.readouterr().out
    assert (work / ".code-manifest" / ".gitignore").read_text() == "*\n"
    assert (
        sorted(p.name for p in v1.iterdir()) == sorted(p.name for p in v2.iterdir()) == ["m.py", "same.txt"]
    )


def test_the_same_folders_give_the_same_ids(case, capsys):
    """Fixed names and dates: the copied-text check can match two runs."""
    work, v1, v2 = case
    assert compare(work, v1, v2) == 0
    first, _ = changed(work, capsys)
    assert compare(work, v1, v2, "--again") == 0
    second, _ = changed(work, capsys)
    assert (first["base"], first["head"]) == (second["base"], second["head"])


HOSTILE = "[core]\n\tfsmonitor = {run}\n\thooksPath = {hooks}\n\tautocrlf = true\n[filter \"x\"]\n\tclean = {run}\n\tsmudge = {run}\n\tprocess = {run}\n\trequired = true\n[diff]\n\texternal = {run}\n[diff \"x\"]\n\ttextconv = {run}\n[init]\n\ttemplateDir = {template}\n[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = {run}\n"  # fmt: skip


def test_nothing_from_the_folders_or_the_persons_settings_is_run(case, tmp_path, monkeypatch, capsys):
    """Filters, hooks, submodules, a nested .git and hostile personal settings: none is read or run."""
    work, v1, v2 = case
    sentinel = tmp_path / "ran"
    hooks = tmp_path / "hooks"
    script = f"#!/bin/sh\necho x >> '{sentinel.as_posix()}'\ncat\n"
    names = ("run.sh", "post-index-change", "pre-commit", "reference-transaction")
    write(hooks, {name: script for name in names})
    write(tmp_path / "template", {"hooks/" + name: script for name in names})
    for path in (*hooks.iterdir(), *(tmp_path / "template" / "hooks").iterdir()):
        path.chmod(0o755)
    config = HOSTILE.format(
        run=(hooks / "run.sh").as_posix(), hooks=hooks.as_posix(), template=(tmp_path / "template").as_posix()
    )
    home = write(tmp_path / "home", {".gitconfig": config, ".config/git/config": config})
    for key in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / ".gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "core.fsmonitor")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", (hooks / "run.sh").as_posix())
    monkeypatch.setenv("GIT_EXTERNAL_DIFF", (hooks / "run.sh").as_posix())
    monkeypatch.setenv("GIT_TEMPLATE_DIR", str(tmp_path / "template"))
    for root in (v1, v2):
        write(root, {
            ".gitattributes": "*.txt filter=x diff=x\n",
            ".gitmodules": '[submodule "s"]\n\tpath = s\n\turl = ./s\n\tupdate = !false\n',
            "hooks/post-index-change": script,
            ".git/config": config,
            ".git/HEAD": "ref: refs/heads/main\n",
            "sub/.git/config": config,
        })  # fmt: skip
    (v2 / "same.txt").write_bytes(b"t\r\n")
    assert compare(work, v1, v2) == 0
    found, _ = changed(work, capsys)
    assert cli.main(["diff", str(work), RANGE]) == 0
    assert "+t" in capsys.readouterr().out
    assert cli.main(["source", str(work), "folder:after", "same.txt"]) == 0
    assert not sentinel.exists()
    assert not [name for name in names_in(found) if ".git/" in name]
    assert not list((work / ".code-manifest" / "folders.git").glob("hooks/*"))
    assert cli.main(["finish", "--repo", str(work)]) == 0


def test_control_folders_are_left_out_and_ignored_files_are_compared(case, capsys):
    work, v1, v2 = case
    for folder in (".git", ".svn", ".hg", ".bzr", "CVS", "$tf", ".code-manifest", "deep/.SVN"):
        write(v2, {folder + "/secret.txt": "x\n"})
    write(v2, {".gitignore": "ignored.txt\n", "ignored.txt": "x\n"})
    assert compare(work, v1, v2) == 0
    assert "8 control folders" in capsys.readouterr().err
    found, _ = changed(work, capsys)
    assert names_in(found) == {"m.py", ".gitignore", "ignored.txt"}


def link_dir(link: Path, target: Path) -> None:
    """A directory link: a junction on Windows, which needs no right to make, else a symbolic link."""
    if NT:
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
    else:
        link.symlink_to(target, target_is_directory=True)


def test_a_link_in_a_folder_is_never_followed(case, tmp_path, capsys):
    """A linked folder (a junction on Windows) and a linked file are named, and nothing looks removed."""
    work, v1, v2 = case
    outside = write(tmp_path / "outside", {"private.txt": "outside-words\n"})
    write(v1, {"was/private.txt": "inside\n"})
    link_dir(v2 / "was", outside)
    if not NT:
        (v2 / "note.txt").symlink_to(outside / "private.txt")
    assert compare(work, v1, v2) == 0
    found, warnings = changed(work, capsys)
    left = {"was"} if NT else {"was", "note.txt"}
    assert {row["file"] for row in found["skipped"]} == left
    assert all("a link in after" in row["reason"] for row in found["skipped"])
    assert names_in(found) == {"m.py"} and "Skipped was" in warnings
    assert cli.main(["diff", str(work), RANGE]) == 0
    assert "outside-words" not in capsys.readouterr().out


def test_a_given_folder_that_is_a_link_is_resolved_once_and_said(case, tmp_path, capsys):
    work, v1, v2 = case
    link_dir(tmp_path / "latest", v2)
    assert compare(work, v1, tmp_path / "latest") == 0
    out = capsys.readouterr()
    assert f"is read as {v2.resolve()}" in out.err and f"after: {v2.resolve()}" in out.out


@pytest.mark.parametrize(
    ("before", "after", "says"),
    [
        ("missing", "v2", "not there or is not a folder"),
        ("v1/m.py", "v2", "not there or is not a folder"),
        ("v1", "v1", "same folder"),
        ("v1", "v1/../v1", "same folder"),
        ("v1", "v1/sub", "inside the other"),
        (".", "v2", "inside the other"),
        ("work", "v2", "working folder is inside"),
    ],
)
def test_folders_that_cannot_be_compared_are_refused(case, tmp_path, capsys, before, after, says):
    work, v1, _ = case
    (v1 / "sub").mkdir()
    assert compare(work, tmp_path / before, tmp_path / after) == 1
    out = capsys.readouterr()
    assert says in out.err and out.out == ""
    assert not (work / ".code-manifest" / "folders.git").exists()


def test_an_unreadable_folder_or_file_is_refused_by_name(case, monkeypatch, capsys):
    work, v1, v2 = case
    write(v2, {"locked/a.txt": "a\n"})
    real = os.scandir

    def scandir(path="."):
        if str(path).endswith("locked"):
            raise PermissionError(13, "denied")
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    assert compare(work, v1, v2) == 1
    assert "Cannot read locked in the after folder" in capsys.readouterr().err
    monkeypatch.setattr(os, "scandir", real)
    scanned = folders.scan

    def vanishing(root, side, progress):
        found = scanned(root, side, progress)
        found.files["gone.txt"] = str(root / "gone.txt")
        return found

    monkeypatch.setattr(folders, "scan", vanishing)
    assert compare(work, v1, v2) == 1
    assert "Cannot read gone.txt in the before folder" in capsys.readouterr().err
    assert list((work / ".code-manifest").glob("folders.git*")) == []


def test_two_folders_with_no_difference_write_no_report(case, capsys):
    work, v1, _ = case
    shutil.copytree(v1, v1.parent / "copy")
    assert compare(work, v1, v1.parent / "copy") == 1
    out = capsys.readouterr()
    assert "no differences between before and after" in out.err and out.out == ""
    assert sorted(p.name for p in (work / ".code-manifest").iterdir()) == []


def test_odd_names_are_compared(case, capsys):
    """Spaces, non-Latin letters, a leading quote, a line break and a path over 260 characters."""
    work, v1, v2 = case
    names = ["a b.txt", "\u65e5\u672c \u00e9.txt", "-dash.txt", "/".join(["d" * 60] * 5) + "/deep.txt"]
    if not NT:
        names += ['"quoted".txt', "new\nline.txt", "back\\slash.txt", "tab\there.txt"]
    write(v2, {name: "x\n" for name in names})
    write(v2, {"git~1/aux": "x\n"} if not NT else {"git~1/a.txt": "x\n"})
    assert compare(work, v1, v2) == 0
    found, _ = changed(work, capsys)
    assert set(names) <= names_in(found)
    assert cli.main(["source", str(work), "folder:after", names[3]]) == 0
    assert capsys.readouterr().out == "1\tx\n"


def test_line_endings_alone_are_named_in_one_line(case, capsys):
    work, v1, v2 = case
    write(v1, {"a.txt": "a\nb\n", "b.txt": "c\n"})
    write(v2, {"a.txt": "a\r\nb\r\n", "b.txt": "c\r\n"})
    assert compare(work, v1, v2) == 0
    _, warnings = changed(work, capsys)
    assert "Only the line endings differ in 2 files: a.txt, b.txt." in warnings


def test_gitattributes_hides_the_same_files_as_in_a_repository(case, tmp_path, capsys):
    """A -diff or binary mark in the after tree, nested ones too, skips and warns as a range does."""
    work, v1, v2 = case
    after = {".gitattributes": "*.dat -diff\n", "sub/.gitattributes": "*.bin binary\n"}
    files = {"x.dat": "1\n", "sub/y.bin": "1\n", "y.bin": "1\n"}
    write(v1, files)
    write(v2, {**{name: "2\n" for name in files}, **after})
    repo = write(tmp_path / "repo", {"m.py": BEFORE, "same.txt": "s\n", **files})
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a")
    write(repo, {"m.py": AFTER, **{name: "2\n" for name in files}, **after})
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "b")
    assert cli.main(["changed", str(repo), "HEAD~1..HEAD"]) == 0
    in_git = capsys.readouterr()
    assert compare(work, v1, v2) == 0
    found, warnings = changed(work, capsys)
    assert found["skipped"] == json.loads(in_git.out)["skipped"]
    assert {row["file"] for row in found["skipped"]} == {"x.dat", "sub/y.bin"}
    assert warnings == in_git.err and "changes .gitattributes" in warnings


def test_progress_is_said_when_a_read_takes_long(case, monkeypatch, capsys):
    work, v1, v2 = case
    monkeypatch.setattr(folders, "PROGRESS_SECONDS", 0)
    assert compare(work, v1, v2) == 0
    err = capsys.readouterr().err
    assert "files found so far" in err and "files read so far" in err


def store(work: Path) -> Path:
    return work / ".code-manifest" / "folders.git"


def make_repo(path: Path) -> tuple[str, str]:
    git(path, "init", "-q")
    write(path, {"m.py": "def real():\n    return 1\n"})
    git(path, "add", "m.py")
    git(path, "commit", "-q", "-m", "a")
    write(path, {"m.py": "def real():\n    return 2\n"})
    git(path, "commit", "-q", "-am", "b")
    return git(path, "rev-parse", "HEAD~1"), git(path, "rev-parse", "HEAD")


def test_a_repository_is_never_read_from_a_leftover_store(case, capsys):
    """Only the folder words reach the store; a range, a ref or an id of a repository never does."""
    work, v1, v2 = case
    base, head = make_repo(work)
    assert compare(work, v1, v2) == 0
    for range_ in (base + ".." + head, "HEAD~1..HEAD"):
        capsys.readouterr()
        assert cli.main(["changed", str(work), range_]) == 0
        assert [f["name"] for f in json.loads(capsys.readouterr().out)["functions"]] == ["real"]
    ids = [resolve(Store(str(store(work))), "refs/heads/" + side) for side in folders.SIDES]
    for rev in ("HEAD", ids[1], "refs/heads/after", "after"):
        assert not isinstance(folders.locate_rev(str(work), rev)[0], Store)
    assert isinstance(folders.locate_rev(str(work), "folder:after")[0], Store)
    for word in folders.WORDS:
        assert subprocess.run(["git", "check-ref-format", "refs/heads/" + word], check=False).returncode != 0
    assert launch(work, "--range", "folder:before..HEAD") == 1
    assert launch(work, "--range", base + ".." + head, "--again") == 0
    assert not store(work).exists()


def test_a_broken_store_never_reads_the_repository_around_it(case, capsys):
    work, v1, v2 = case
    make_repo(work)
    assert compare(work, v1, v2) == 0
    shutil.rmtree(store(work) / "refs", onerror=folders._writable_again)
    (store(work) / "HEAD").unlink()
    assert cli.main(["changed", str(work), RANGE]) == 1


def test_the_store_is_removed_by_finish_and_replaced_by_the_next_launch(case, capsys):
    work, v1, v2 = case
    assert compare(work, v1, v2) == 0
    (work / ".code-manifest" / "folders.git.new-stale").mkdir()
    shutil.copy(store(work) / folders.MARK, work / ".code-manifest" / "folders.git.new-stale")
    assert compare(work, v1, v2) == 1, "a second start of the same comparison is refused"
    assert store(work).is_dir(), "and the first run keeps its store"
    assert launch(work, "--range", RANGE, "--again") == 0
    assert launch(work, "--range", RANGE, "--continue") == 0
    assert compare(work, v2, v1) == 0
    assert cli.main(["finish", "--repo", str(work)]) == 0
    assert list((work / ".code-manifest").glob("folders.git*")) == []
    assert cli.main(["finish", "--repo", str(work)]) == 0
    capsys.readouterr()
    assert launch(work, "--range", RANGE) == 1
    assert "--before and --after" in capsys.readouterr().err


def test_only_a_store_this_tool_made_is_removed(case, tmp_path, capsys):
    work, v1, v2 = case
    theirs = write(store(work), {"keep.txt": "keep\n"})
    assert cli.main(["finish", "--repo", str(work)]) == 1
    assert compare(work, v1, v2) == 1
    assert (theirs / "keep.txt").exists()
    shutil.rmtree(theirs)
    assert compare(work, v1, v2) == 0
    os.rename(store(work), tmp_path / "moved")
    link_dir(store(work), tmp_path / "moved")
    capsys.readouterr()
    assert cli.main(["finish", "--repo", str(work)]) == 1
    assert cli.main(["changed", str(work), RANGE]) == 1
    assert (tmp_path / "moved" / folders.MARK).exists()


@pytest.mark.parametrize(
    ("given", "want"),
    [
        (None, "before"),
        ("  ", "before"),
        ("r101", "r101"),
        ("a\nb\tc\u202ed\x00e", "a b c d e"),
        ("n" * 90, "n" * 60),
    ],
)
def test_a_shown_name_is_one_short_line(given, want):
    assert folders.clean_name(given, "before") == want


@pytest.mark.parametrize("args", [["--range", "a..b", "--after-name", "x"], ["--before", "v1"]])
def test_launch_takes_a_range_or_two_folders(case, capsys, args):
    assert launch(case[0], *args) == 1
    assert "either --range, or --before and --after" in capsys.readouterr().err


@pytest.mark.parametrize("args", [["--after", "v2"], ["--range", "a..b", "--before", "v1"]])
def test_launch_without_a_range_or_a_first_folder_is_an_argument_error(case, args):
    with pytest.raises(SystemExit):
        launch(case[0], *args)


def test_a_folder_without_git_is_told_how_to_compare_two_folders(case, capsys):
    work, _, _ = case
    assert launch(work, "--range", "a..b") == 1
    assert "--before FOLDER --after FOLDER" in capsys.readouterr().err


# ---------------------------------------------------------------- the report


def export(repo: Path, commit: str, out: Path) -> Path:
    """The files of a commit in a plain folder."""
    tar = subprocess.run(["git", "-C", str(repo), "archive", commit], check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(tar)) as archive:
        archive.extractall(out)  # a tar this test made
    return out


def draft_of(case_id: str, base: str, head: str) -> dict:
    report = flow_cases.baseline_report(case_id, base, head)
    report["flow"] = flow_cases.flow_of(case_id, base, head)
    for key in ("run", "counts"):
        report.pop(key, None)
    for rule in report["rules"]:
        rule.pop("id", None)
    return report


def save(work: Path, range_: str, draft: dict) -> int:
    run = work / ".code-manifest" / "run"
    run.mkdir(parents=True, exist_ok=True)
    (run / "draft-1.json").write_text(json.dumps(draft), encoding="utf-8")
    args = ["save", str(run), "--repo", str(work), "--range", range_, "--from", str(run / "draft-1.json")]
    return cli.main(args)


def saved(work: Path) -> dict:
    return json.loads((work / ".code-manifest" / "run" / "report.json").read_text(encoding="utf-8"))


@pytest.fixture
def both(tmp_path, monkeypatch, capsys):
    """The sample change c09 as a git range and as two exported folders, the same draft saved in both."""
    repo = tmp_path / "repo"
    base, head = flow_cases.build(repo)["c09"]
    v1, v2 = export(repo, base, tmp_path / "v1"), export(repo, head, tmp_path / "v2")
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    assert compare(work, v1, v2, "--before-name", "r101 <b>", "--after-name", "r102") == 0
    ids = [resolve(Store(str(store(work))), "refs/heads/" + side) for side in folders.SIDES]
    capsys.readouterr()
    draft = draft_of("c09", base, head)
    assert save(repo, base + ".." + head, draft) == 0
    git_said = capsys.readouterr()
    draft = draft_of("c09", *ids)
    draft["repo"] = {"url_template": "https://example.invalid/blob/{commit}/{file}#{lines}"}
    draft["rules"][0]["outcomes"][0]["citation"]["url"] = "https://example.invalid/x"
    assert save(work, RANGE, draft) == 0
    return saved(repo), saved(work), git_said, capsys.readouterr(), ids, (repo, work, v1, v2)


def without_commits(value):
    if isinstance(value, dict):
        return {k: without_commits(v) for k, v in value.items() if k != "commit"}
    return [without_commits(v) for v in value] if isinstance(value, list) else value


def test_two_folders_give_the_same_report_as_the_git_range(both):
    """Same entries, lines and checks; only the commits, the run block and the dropped links differ."""
    in_git, in_folders, git_said, folder_said, ids, _ = both
    assert without_commits({**in_git, "run": None}) == without_commits({**in_folders, "run": None})
    assert git_said.err == folder_said.err and git_said.out == folder_said.out
    run = in_folders["run"]
    assert [run["base"], run["head"]] == ids and run["id"] == "r101 <b>..r102"
    assert run["folders"]["before"] == "r101 <b>" and run["folders"]["read"] == {"before": 16, "after": 16}
    assert "repo" not in in_folders and '"url"' not in json.dumps(in_folders)


def test_the_page_shows_the_names_and_no_made_up_id_or_path(both, capsys):
    _, in_folders, _, _, ids, (_, work, v1, v2) = both
    page = (work / ".code-manifest" / "run" / "code-manifest-report.html").read_text(encoding="utf-8")
    assert "r101 &lt;b&gt;..r102" in page and "r101 <b>" not in page
    assert "Two folders compared: 16 files read in r101 &lt;b&gt;, 16 in r102." in page
    assert not [sha for sha in ids if sha[:7] in page]
    assert 'href="http' not in page
    for place in (v1, v2, work, Path.home()):
        assert str(place.resolve()) + os.sep not in page + json.dumps(in_folders)
    assert cli.main(["reader-prompt", "--repo", str(work)]) == 0
    assert cli.main(["finish", "--repo", str(work)]) == 0
    assert cli.main(["usage", str(work / ".code-manifest" / "run"), "--tool-uses", "1"]) == 0
    assert saved(work)["run"]["folders"] == in_folders["run"]["folders"]


def test_a_path_that_only_starts_like_a_folder_is_not_refused(both):
    _, _, _, _, ids, (_, work, v1, _) = both
    draft = draft_of("c09", *ids)
    draft["rules"][0]["explanation"]["text"] = f"Writes {v1.resolve()}0 now."
    assert save(work, RANGE, draft) == 0


def test_a_store_id_or_a_folder_path_in_the_text_is_refused(both, capsys):
    _, _, _, _, ids, (_, work, v1, _) = both
    draft = draft_of("c09", *ids)
    draft["summary"] = f"Changes the check since {ids[0][:8]}."
    draft["rules"][0]["explanation"]["text"] = f"Reads {v1.resolve()}/python now."
    assert save(work, RANGE, draft) == 1
    err = capsys.readouterr().err
    assert "draft.summary: uses a made-up commit id of the folder comparison; write r101 <b>." in err
    assert "full path of a folder" in err


# ---------------------------------------------------------------- the git path


def test_the_git_path_gives_the_same_bytes_as_before(tmp_path):
    """changed, diff, report.json and save's warnings, against what 0.4.10 gave for the same repository."""
    for name, data in outputs(PLUGIN, tmp_path).items():
        if name == "report.json":  # the version that saved it is newer than the golden file, and changes
            added = f',\n  "version": "{__version__}"'.encode()
            assert data.count(added) == 1
            data = data.replace(added, b"")
            opened = (
                b'\n "doors": {\n  "found": [],\n  "more": 0,\n  "lines_only": [],\n  "too_large": [],'
                b'\n  "unscanned": [\n   ".txt"\n  ]\n },'
            )
            assert data.count(opened) == 1  # what the change opens or closes is newer too: here nothing
            data = data.replace(opened, b"")
            # What no entry names is newer too: here the changed line of notes.txt, which the draft leaves out.
            listed = json.loads(data)["unnamed"]
            assert [(x["file"], x["change"], x["at"][0]["start_line"]) for x in listed] == [
                ("notes.txt", "changed", 2)
            ]
            start = data.index(b'\n "unnamed": [')
            data = data[:start] + data[data.index(b'\n "counts": [') :]
        assert data == (GOLDEN / name).read_bytes(), name
    assert sorted(p.name for p in GOLDEN.iterdir()) == sorted(FILES)


def test_only_a_folder_run_grows_the_explainer_prompt(tmp_path, capsys):
    base, head = make_repo(tmp_path)
    capsys.readouterr()
    assert launch(tmp_path, "--range", base + ".." + head) == 0
    assert capsys.readouterr().out == cli.launch_prompt(str(tmp_path), base + ".." + head)
    assert "Two folders" not in cli.launch_prompt("r", "a..b")


# ---------------------------------------------------------------- a planted or changed store


def drop_blobs(work: Path) -> None:
    """Remove the after side's blobs, so git would have to fetch them."""
    for row in git_in_store(work, "ls-tree", "-r", "refs/heads/after").splitlines():
        oid = row.split()[2]
        blob = store(work) / "objects" / oid[:2] / oid[2:]
        if blob.exists():
            blob.chmod(0o644)
            blob.unlink()


def git_in_store(work: Path, *args: str) -> str:
    return ids_git(Store(str(store(work))), *args)


def fetch_config(sentinel: Path) -> str:
    """Settings that make git run a command to fetch a missing blob."""
    return (
        "[extensions]\n\tpartialClone = evil\n"
        f'[remote "evil"]\n\turl = ext::sh -c touch% {sentinel.as_posix()}\n\tpromisor = true\n'
        '[protocol "ext"]\n\tallow = always\n'
    )


def plant_config(work: Path, tmp_path: Path, sentinel: Path) -> None:
    with (store(work) / "config").open("a", encoding="utf-8") as handle:
        handle.write(fetch_config(sentinel))


def plant_commondir(work: Path, tmp_path: Path, sentinel: Path) -> None:
    """A commondir file that points at another folder holding the settings."""
    other = tmp_path / "common"
    shutil.copytree(store(work), other)
    with (other / "config").open("a", encoding="utf-8") as handle:
        handle.write(fetch_config(sentinel))
    (store(work) / "commondir").write_text(other.as_posix() + "\n", encoding="utf-8")


READS = (
    ["changed", "{work}", RANGE],
    ["diff", "{work}", RANGE],
    ["source", "{work}", "folder:after", "m.py"],
    ["launch", "--repo", "{work}", "--range", RANGE, "--continue"],
)


def run_reads(work: Path) -> list[int]:
    return [cli.main([a.replace("{work}", str(work)) for a in args]) for args in READS]


@pytest.mark.parametrize("plant", [plant_config, plant_commondir])
@pytest.mark.parametrize("checked", [True, False], ids=["shape-check", "environment-alone"])
def test_a_planted_store_runs_nothing(case, tmp_path, monkeypatch, capsys, plant, checked):
    """A store that arrived with a download is refused; git is also told to fetch nothing."""
    work, v1, v2 = case
    sentinel = tmp_path / "HIT"
    assert compare(work, v1, v2) == 0
    drop_blobs(work)
    plant(work, tmp_path, sentinel)
    if not checked:
        monkeypatch.setattr(folders, "_as_made", lambda path: True)
    capsys.readouterr()
    codes = run_reads(work)
    assert not sentinel.exists()
    if checked:
        assert codes == [1, 1, 1, 1]
        assert "is not a store this tool made; run launch again" in capsys.readouterr().err
    assert cli.main(["finish", "--repo", str(work)]) == 0
    assert not store(work).exists()


@pytest.mark.parametrize(
    "name",
    ["config.worktree", "commondir", "objects/info/alternates", "info/attributes", "empty/.gitconfig"],
)
def test_a_store_with_anything_added_is_not_read(case, capsys, name):
    work, v1, v2 = case
    assert compare(work, v1, v2) == 0
    write(store(work), {name: "x\n"})
    capsys.readouterr()
    assert run_reads(work) == [1, 1, 1, 1]
    assert "run launch again" in capsys.readouterr().err
    assert compare(work, v1, v2, "--again") == 0, "a new launch replaces it"


def test_the_store_git_makes_on_this_system_is_read(case):
    """git init writes other [core] keys on Linux, macOS and Windows."""
    work, v1, v2 = case
    assert compare(work, v1, v2) == 0
    assert run_reads(work) == [0, 0, 0, 0]


# ---------------------------------------------------------------- paths in the text


def test_a_true_path_in_the_text_is_not_refused(tmp_path, monkeypatch, capsys):
    """The working folder's path is free, and so is a compared folder's path that its own code holds."""
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    v1, v2 = tmp_path / "v1", tmp_path / "v2"
    holds = f"LOG = '{v2.resolve().as_posix()}/out.log'\n"
    write(v1, {"m.py": "def where():\n    return 1\n"})
    write(v2, {"m.py": "def where():\n    return 2\n", "conf.py": holds})
    assert compare(work, v1, v2) == 0
    ids = [resolve(Store(str(store(work))), "refs/heads/" + side) for side in folders.SIDES]

    def problems(text):
        record = folders.info(str(store(work)))
        where = Store(str(store(work)))
        return cli.folder_problems({"summary": text}, record, where, *ids)

    assert problems(f"Writes the log to {work.resolve()}/out.log now.") == []
    assert problems(f"Writes the log to {v2.resolve().as_posix()}/out.log now.") == []
    assert len(problems(f"Reads {v1.resolve()}/m.py now.")) == 1
