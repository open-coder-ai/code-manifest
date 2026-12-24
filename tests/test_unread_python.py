"""Made Python files that the parser cannot hold: each is said to be unread, and the rest still stands."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_floor import git

import code_manifest
from code_manifest.doors import hits
from code_manifest.impact import changed_functions, unparsed_warnings
from code_manifest.impact_names import exclusive, parse_functions
from code_manifest.whole.needs import needs
from code_manifest.whole.scan import read_functions, scan

# Where the tested package is, for a child process.
PLUGIN = Path(code_manifest.__file__).resolve().parent.parent
HEAD = "def before():\n    pass\n\n\n"
# The long chain ends Python 3.10 itself; the shorter one is past the limit and raises on 3.11 to 3.13.
MADE = {
    "operators": "x = " + "1+" * 12000 + "1\n",
    "attributes": "x = a" + ".b" * 12000 + "\n",
    "power": "x = " + "1**" * 12000 + "1\n",
    "not": "x = " + "not " * 12000 + "1\n",
    "elif": "if a:\n    pass\n" + "elif a:\n    pass\n" * 12000,
    "f-string": 'x = f"{1' + "+1" * 12000 + '}"\n',
    "null byte": "x = 1\x00\n",
}
DEADLY = {
    "operators": "x = " + "1+" * 450_000 + "1\n",
    "f-string": 'x = f"{1' + "+1" * 450_000 + '}"\n',
}
ORDINARY = {
    "a long table": "TABLE = {\n" + "".join(f'    "k.{i}": (a.b, -{i}),\n' for i in range(20000)) + "}\n",
    "a generated parser": "".join(
        f"def rule_{i}(p):\n    if p.peek() == '(' and p.next.kind != 'end':\n"
        f"        return p.node(p.items[{i}], p.pos + 1)\n    return None\n\n\n"
        for i in range(1500)
    ),
    "a long f-string": 'PAGE = f"""<p class="a-b">{title}</p>\n' + "<br/>\n" * 1000 + '"""\n',
}


@pytest.mark.parametrize("made", MADE)
def test_a_made_file_is_not_read_and_nothing_is_raised(made):
    text = HEAD + MADE[made]
    assert parse_functions(text, "x.py") == []
    assert exclusive(text, 1, 2) is False
    functions, why, _ = read_functions(text, "x.py", "python")
    assert functions == [] and why
    assert hits(text, "x.py")[1] is True
    assert hits(text, "setup.py")[1] is True


@pytest.mark.parametrize("made", DEADLY)
def test_a_made_file_does_not_end_the_program(made, tmp_path):
    path = tmp_path / "made.py"
    path.write_text(HEAD + DEADLY[made], encoding="utf-8")
    script = tmp_path / "read.py"
    script.write_text(
        "import sys\nfrom code_manifest.impact_names import exclusive, parse_functions\n"
        "from code_manifest.doors import hits\nfrom code_manifest.whole.scan import read_functions\n"
        "text = open(sys.argv[1], encoding='utf-8').read()\n"
        "assert parse_functions(text, 'x.py') == [] and exclusive(text, 1, 2) is False\n"
        "assert read_functions(text, 'x.py', 'python')[1] and hits(text, 'x.py')[1]\n",
        encoding="utf-8",
    )
    env = {**os.environ, "PYTHONPATH": str(PLUGIN)}
    done = subprocess.run([sys.executable, str(script), str(path)], env=env, capture_output=True, check=False)
    assert done.returncode == 0, done.stderr[-2000:]


@pytest.mark.parametrize("ordinary", ORDINARY)
def test_an_ordinary_large_file_is_still_read(ordinary):
    text = HEAD + ORDINARY[ordinary]
    names = [f["name"] for f in parse_functions(text, "x.py")]
    assert names[0] == "before" and len(names) == 1 + ORDINARY[ordinary].count("\ndef ") + (
        ORDINARY[ordinary].startswith("def ")
    )
    assert read_functions(text, "x.py", "python")[1] is None
    assert hits(text, "x.py")[1] is False


@pytest.mark.parametrize("item", ["1+" * 12000 + "1", "1**" * 12000 + "1", "a" + ".b" * 450_000])
def test_a_made_dependency_list_gives_no_packages(item):
    assert needs(f"[project]\ndependencies = [{item}]\n", "pyproject.toml") == []


@pytest.mark.parametrize("made", ["operators", "power", "null byte"])
def test_the_rest_of_both_reports_stands(made, tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "good.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (tmp_path / "made.py").write_text("x = 1\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-q", "-m", "base")
    base = git(tmp_path, "rev-parse", "HEAD")
    (tmp_path / "good.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    (tmp_path / "made.py").write_bytes((HEAD + MADE[made]).encode("utf-8"))
    git(tmp_path, "commit", "-q", "-am", "head")
    range_ = base + ".." + git(tmp_path, "rev-parse", "HEAD")

    assert [f["name"] for f in changed_functions(str(tmp_path), range_)] == ["f"]
    warned = unparsed_warnings(str(tmp_path), range_)
    # git calls a file with a null byte binary, so the change report does not parse it at all.
    said = "made.py does not parse as Python at the head commit; its functions are not listed."
    assert warned == ([] if made == "null byte" else [said])
    found = scan(str(tmp_path), "HEAD")
    assert [f.name for f in found.explained] == ["good.py"]
    assert [name for name, _ in found.unreadable] == ["made.py"]
