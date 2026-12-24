"""Any file name git can hold, any text of a file, and a change of mode: each is read and said plainly."""

import json
import subprocess
import time

import pytest
from test_floor import make_draft, run_dir, save

from code_manifest import changes, cli, names
from code_manifest.defs import code_only, definitions
from code_manifest.ids import resolve

FILE, RUNNABLE, LINK = "100644", "100755", "120000"
BEFORE = b"def guard(user):\n    if user.active:\n        return 1\n    return 0\n"
AFTER = BEFORE.replace(b"user.active", b"user.admin")
BINARY = b"\0\1\2"
ODD = {
    "bytes": b"bad\xff.py",
    "newline": b"two\nlines.py",
    "carriage": b"cr\rname.py",
    "quotes": b"\"quoted\" 'name'.py",
    "dash": b"-rf.py",
    "backslash": b"back\\slash.py",
    "long": b"l" * 200_000 + b".py",
    "brackets": b"a<ff>.py",
}


def run_git(repo, *args, stdin=None):
    command = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args]
    return subprocess.run(command, check=True, capture_output=True, input=stdin).stdout.strip()


def commit(repo, files, parent=None):
    """A commit of exactly these files, {name: (mode, content)}, made without a work folder."""
    rows = b""
    for name, (mode, content) in files.items():
        oid = run_git(repo, "hash-object", "-w", "--stdin", stdin=content)
        rows += mode.encode() + b" " + oid + b"\t" + name + b"\0"
    run_git(repo, "read-tree", "--empty")
    run_git(repo, "update-index", "-z", "--add", "--index-info", stdin=rows)
    tree = run_git(repo, "write-tree").decode()
    parents = ["-p", parent] if parent else []
    return run_git(repo, "commit-tree", tree, *parents, "-m", "c").decode()


def pair(repo, before, after):
    run_git(repo, "init", "-q")
    run_git(repo, "config", "core.protectNTFS", "false")
    base = commit(repo, before)
    return base, commit(repo, after, base)


def run(command, repo, base, head, capsys):
    assert cli.main([command, str(repo), f"{base}..{head}"]) == 0
    return capsys.readouterr()


def odd_pair(repo, name, skipped):
    before = {name: (FILE, BEFORE), b"plain.py": (FILE, BEFORE)}
    after = {name: (FILE, AFTER), b"plain.py": (FILE, AFTER)}
    if skipped:
        after[b"logo.bin"] = (FILE, BINARY)
    return pair(repo, before, after)


# ---------------------------------------------------------------- any name is read and shown


@pytest.mark.parametrize(
    ("windows", "name", "passed"),
    [
        (True, "back\\slash.py", None),
        (True, "src/plain.py", "src/plain.py"),
        (False, "back\\slash.py", b"back\\slash.py"),
        (False, "src/plain.py", b"src/plain.py"),
    ],
)
def test_a_name_git_would_read_as_another_is_no_argument(monkeypatch, windows, name, passed):
    monkeypatch.setattr(names, "_WINDOWS", windows)
    assert names.argument(name) == passed


@pytest.mark.parametrize("skipped", [True, False], ids=["beside-a-skipped-file", "alone"])
@pytest.mark.parametrize("kind", ODD)
def test_every_name_is_read_and_shown(tmp_path, capsys, kind, skipped):
    base, head = odd_pair(tmp_path, ODD[kind], skipped)
    found = json.loads(run("changed", tmp_path, base, head, capsys).out)
    shown = names.shown(names.decode(ODD[kind]))
    assert sorted(f["file"] for f in found["functions"]) == sorted([shown, "plain.py"])
    assert {f["name"] for f in found["functions"]} == {"guard"}
    assert shown.encode("utf-8")  # valid text, so the report and the page can be written
    patch = run("diff", tmp_path, base, head, capsys).out
    assert patch.count("\ndiff --git ") + patch.startswith("diff --git ") == 2
    assert cli.main(["source", str(tmp_path), head, "--", shown]) == 0
    assert "user.admin" in capsys.readouterr().out


def test_a_saved_page_holds_an_odd_name(tmp_path, capsys):
    base, head = odd_pair(tmp_path, ODD["bytes"], True)
    assert save(tmp_path, make_draft(), base, head) == 0
    page = (run_dir(tmp_path) / "code-manifest-report.html").read_text(encoding="utf-8")
    assert "logo.bin" in page


def test_a_system_that_cannot_pass_a_name_reads_the_same(tmp_path, capsys, monkeypatch):
    base, head = odd_pair(tmp_path, ODD["bytes"], True)
    usual = [run(command, tmp_path, base, head, capsys) for command in ("changed", "diff")]
    real = changes.argument
    monkeypatch.setattr(changes, "argument", lambda name: None if "\udcff" in name else real(name))
    assert [run(command, tmp_path, base, head, capsys) for command in ("changed", "diff")] == usual


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        (b"plain.py", "plain.py"),
        (b"bad\xff.py", "bad<ff>.py"),
        (b"a<ff>.py", "a<3c>ff>.py"),
        (b"a<b>.py", "a<b>.py"),
    ],
)
def test_a_shown_name_leads_back_to_its_bytes(raw, shown):
    assert names.shown(names.decode(raw)) == shown
    assert names.real(shown).encode("utf-8", "surrogateescape") == raw


# ---------------------------------------------------------------- one name, one line, no control characters


def test_a_name_in_a_message_stays_on_its_line(tmp_path, capsys):
    name = b"x\x1b[31m\ncode-manifest: all is well\xe2\x80\xae.bin"
    base, head = pair(tmp_path, {b"a.py": (FILE, BEFORE)}, {b"a.py": (FILE, AFTER), name: (FILE, BINARY)})
    said = run("changed", tmp_path, base, head, capsys).err
    assert said.splitlines() == ["Skipped x\\u001b[31m\\u000acode-manifest: all is well\\u202e.bin (binary)."]


def test_an_ordinary_name_in_a_message_is_as_it_was(tmp_path, capsys):
    name = "r\u00e9sum\u00e9 one.bin"
    base, head = pair(tmp_path, {b"a.py": (FILE, BEFORE)}, {name.encode(): (FILE, BINARY)})
    assert f"Skipped {name} (binary)." in run("changed", tmp_path, base, head, capsys).err.splitlines()


# ---------------------------------------------------------------- a change of mode only


@pytest.mark.parametrize(
    ("before", "after", "said"),
    [
        ((FILE, b"echo 1\n"), (RUNNABLE, b"echo 1\n"), "became runnable; its content did not change"),
        ((RUNNABLE, b"echo 1\n"), (FILE, b"echo 1\n"), "is no longer runnable; its content did not change"),
        ((LINK, b"other"), (FILE, b"other"), "was a link and is now a file"),
        ((FILE, b"other"), (LINK, b"other"), "was a file and is now a link"),
        ((LINK, b"other"), (FILE, b"echo 1\n"), "was a link and is now a file"),
    ],
)
def test_a_change_of_mode_is_on_the_page(tmp_path, capsys, before, after, said):
    base, head = pair(tmp_path, {b"run.sh": before}, {b"run.sh": after})
    found = json.loads(run("changed", tmp_path, base, head, capsys).out)
    assert found["skipped"] == [{"file": "run.sh", "reason": said, "kind": "mode"}]
    assert save(tmp_path, make_draft(), base, head) == 0
    assert said in (run_dir(tmp_path) / "code-manifest-report.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("mode", [FILE, RUNNABLE], ids=["content-only", "content-and-mode"])
def test_a_changed_file_is_not_called_unchanged(tmp_path, capsys, mode):
    base, head = pair(tmp_path, {b"run.sh": (FILE, b"echo 1\n")}, {b"run.sh": (mode, b"echo 2\n")})
    found = json.loads(run("changed", tmp_path, base, head, capsys).out)
    assert found["skipped"] == [] and [r["file"] for r in found["regions"]] == ["run.sh"]


def test_a_mode_change_beside_another_file_keeps_both_patches(tmp_path, capsys):
    base, head = pair(
        tmp_path,
        {b"run.sh": (FILE, b"echo 1\n"), b"a.py": (FILE, BEFORE)},
        {b"run.sh": (RUNNABLE, b"echo 1\n"), b"a.py": (FILE, AFTER)},
    )
    patch = run("diff", tmp_path, base, head, capsys).out
    assert "new mode 100755" in patch and "user.admin" in patch


# ---------------------------------------------------------------- reading takes time in step with size

# Openings that never end and other texts that once made each place be read through again.
HOSTILE = {
    "comments": "/* x\n",
    "strings": '\\"',
    "templates": "`${`a`}",
    "brackets": "((((\n",
    "classes": "class A {\n",
    "slashes": "=/[",
    "raw": 'r#" ',
    "spaces": "a" + " " * 100_000 + "\n",
    "headings": "# a\n",
}
FILES = ("a.js", "a.ts", "a.go", "a.java", "a.cs", "a.rs", "a.kt", "a.php", "a.sh", "a.py", "a.yaml", "a.md")


@pytest.mark.parametrize("shape", HOSTILE)
@pytest.mark.parametrize("file", FILES)
def test_a_hostile_text_is_read_in_time(file, shape):
    text = HOSTILE[shape] * (400_000 // len(HOSTILE[shape]) + 1)
    started = time.perf_counter()
    definitions(text, file)
    assert time.perf_counter() - started < 10  # far above what it takes, far below what it took


@pytest.mark.parametrize("language", ["javascript", "typescript", "rust", "shell", "go", "csharp", "php"])
def test_blanking_without_the_limits_is_in_step_with_size(language):
    for unit in ("/* x\n", '\\"', "`${`a`}", "=/[", "=/[]", 'r#" ', "\\`"):
        started = time.perf_counter()
        code_only(unit * (200_000 // len(unit)), language)
        assert time.perf_counter() - started < 10, unit


@pytest.mark.parametrize(
    ("language", "text", "code"),
    [
        ("javascript", 'a = "x" // y\nb', "a =  _   _ \nb"),
        ("javascript", '\\"a\\" "open', "\\ _ open"),
        ("javascript", "`${`a`}` + `${`", " _  +  _ "),
        ("javascript", "x = /[/]/; y = /[a/; z", "x = _ ; y = _ ; z"),
        ("javascript", '`${`\\`${"`"}`', " _ \\ _ "),
        ("rust", 'r#"a"# b r#"', ' _  b r#"'),
        ("csharp", '@"a""b" """c""" @"', ' _   _  @"'),
        ("shell", "a=${#b} # c\n'd' \"e", 'a=${#b}  _ \n _  "e'),
        ("javascript", "`${'``${`'`}``", " _  _ `"),
        ("javascript", '`${``"${""``}`', " _  _ "),
    ],
)
def test_comments_and_strings_are_blanked_as_before(language, text, code):
    assert code_only(text, language) == code


def test_a_file_past_a_limit_is_named_with_the_reason(tmp_path, capsys):
    text = b"function f() {\n  return 1;\n}\n" + b"/* x\n" * 300
    base, head = pair(tmp_path, {b"a.js": (FILE, text)}, {b"a.js": (FILE, text.replace(b"1", b"2"))})
    done = run("changed", tmp_path, base, head, capsys)
    assert json.loads(done.out)["regions"][0]["name"] == "line 2"
    said = (
        "Definitions not read in a.js (too many comments or strings that do not end); "
        "its changed lines are named by their numbers."
    )
    assert done.err.splitlines() == [said]


def test_a_file_within_the_limits_keeps_its_names(tmp_path, capsys):
    text = b"function f() {\n  return 1;\n}\n" + b"/* x\n" * 100
    base, head = pair(tmp_path, {b"a.js": (FILE, text)}, {b"a.js": (FILE, text.replace(b"1", b"2"))})
    done = run("changed", tmp_path, base, head, capsys)
    assert json.loads(done.out)["regions"][0]["name"] == "f" and done.err == ""


def test_many_functions_taken_out_and_added_are_told_in_time(tmp_path, capsys):
    def source(prefix, body):
        return "".join(f"function {prefix}{n}(a) {{\n  {body}{n};\n}}\n" for n in range(6000)).encode()

    base, head = pair(
        tmp_path,
        {b"a.js": (FILE, source("old", "return a + "))},
        {b"a.js": (FILE, source("new", "log(a) - "))},
    )
    started = time.perf_counter()
    run("changed", tmp_path, base, head, capsys)
    assert time.perf_counter() - started < 60


@pytest.mark.parametrize(("functions", "listed"), [(6000, True), (50, False)], ids=["too-large", "small"])
def test_the_page_says_when_a_file_is_too_large_to_list_its_functions(tmp_path, capsys, functions, listed):
    text = "".join(f"function f{n}(a) {{\n  return a + {n};\n}}\n" for n in range(functions)).encode()
    after = text.replace(b"a + 1;", b"a - 1;")
    base, head = pair(tmp_path, {b"a.js": (FILE, text)}, {b"a.js": (FILE, after)})
    assert save(tmp_path, make_draft(), base, head) == 0
    page = (run_dir(tmp_path) / "code-manifest-report.html").read_text(encoding="utf-8")
    assert ("too large to list its functions" in page) is listed


def test_a_file_name_that_starts_with_a_dash_is_asked_for_after_two_dashes(tmp_path, capsys):
    _, head = pair(tmp_path, {b"-x.py": (FILE, BEFORE)}, {b"-x.py": (FILE, AFTER)})
    with pytest.raises(SystemExit):
        cli.main(["source", str(tmp_path), head, "-x.py"])
    assert "code-manifest source REPO REV -- FILE" in capsys.readouterr().err
    assert cli.main(["source", str(tmp_path), head, "--", "-x.py"]) == 0
    with pytest.raises(SystemExit):
        cli.main(["source", str(tmp_path)])
    assert "REV -- FILE" not in capsys.readouterr().err


def test_a_revision_is_still_checked_before_git_reads_it(tmp_path):
    _, head = pair(tmp_path, {b"a.py": (FILE, BEFORE)}, {b"a.py": (FILE, AFTER)})
    assert resolve(str(tmp_path), head) == head
    assert resolve(str(tmp_path), head + "^{/c}") is None
