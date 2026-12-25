"""`changed` lists the changed Python lines that stand outside every function, too."""

import json

from test_regions import commit_pair

from code_manifest import cli

BEFORE = "LIMIT = 10\n\n\ndef f():\n    return 1\n"


def listed(tmp_path, capsys, after: str) -> dict:
    base, head = commit_pair(tmp_path, {"a.py": BEFORE}, {"a.py": after})
    capsys.readouterr()
    assert cli.main(["changed", str(tmp_path), f"{base}..{head}"]) == 0
    return json.loads(capsys.readouterr().out)


def test_an_edited_constant_is_listed_with_its_line(tmp_path, capsys):
    found = listed(tmp_path, capsys, BEFORE.replace("LIMIT = 10", "LIMIT = 20"))
    assert found["functions"] == []
    (row,) = found["outside_functions"]
    assert (row["file"], row["at"][0]["start_line"]) == ("a.py", 1)


def test_a_change_inside_a_function_lists_no_line_outside(tmp_path, capsys):
    found = listed(tmp_path, capsys, BEFORE.replace("return 1", "return 2"))
    assert [f["name"] for f in found["functions"]] == ["f"]
    assert "outside_functions" not in found
