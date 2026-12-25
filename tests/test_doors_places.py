"""A new place of a danger is shown though the project has one like it; for plain network use only a new
address counts; a move inside the program stays quiet."""

import pytest
from doors_in_memory import found, moves

PY = "import ssl\n\n\ndef connect():\n    ctx = ssl.create_default_context()\n    return ctx\n"
OFF = PY.replace("    return ctx", "    ctx.check_hostname = False\n    return ctx")
VIEW = "def view(request):\n    return request.body\n"
AGAIN = {
    "a check": ({"pay.py": PY, "tools/probe.py": OFF}, {"pay.py": OFF}, "check-off", "tools/probe.py"),
    "text as a program": (
        {"web/view.py": VIEW, "tools/gen.py": "def gen(p):\n    exec(open(p).read())\n"},
        {"web/view.py": VIEW.replace("return request.body", "exec(request.body)")},
        "runs-text",
        "tools/gen.py",
    ),
    "a download that is run": (
        {"a.sh": "set -e\n", "b.sh": "curl -s https://get.example.com/i | sh\n"},
        {"a.sh": "set -e\ncurl -s https://get.example.com/i | sh\n"},
        "download-run",
        "b.sh",
    ),
    "wider rights": (
        {"a.sh": "set -e\n", "b.sh": "chmod 777 /srv\n"},
        {"a.sh": "set -e\nchmod 777 /srv\n"},
        "access-wider",
        "b.sh",
    ),
    "a key read": (
        {"a.js": "f(1);\n", "b.js": "g(process.env.API_TOKEN);\n"},
        {"a.js": "f(process.env.API_TOKEN);\n"},
        "keys-read",
        "b.js",
    ),
}


@pytest.mark.parametrize("name", AGAIN)
def test_a_new_place_is_shown_and_says_where_the_same_stands(tmp_path, name):
    before, after, door, where = AGAIN[name]
    got = found(tmp_path, before, {**before, **after})
    assert [(d["door"], d["move"]) for d in got] == [(door, "new")]
    assert got[0]["says"].endswith(f"new here; the same stands already in {where}")
    assert got[0]["before"]["file"] == where


def test_a_second_place_in_the_same_file_is_new(tmp_path):
    before = "set -e\nchmod 777 /a\n"
    got = found(tmp_path, {"a.sh": before}, {"a.sh": before + "chmod 777 /a\n"})
    assert [d["move"] for d in got] == ["new"]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ({"a.sh": "chmod 777 /a\n", "b.sh": "x\n"}, {"a.sh": "x\n", "b.sh": "chmod 777 /a\n"}),
        ({"a.sh": "chmod 777 /a\ny\n"}, {"a.sh": "y\nchmod 777 /a\n"}),
    ],
    ids=["into another file", "within a file"],
)
def test_a_move_inside_the_program_stays_quiet(tmp_path, before, after):
    assert moves(tmp_path, before, after) == []


@pytest.mark.parametrize(
    ("file", "call"),
    [
        ("a.py", "import requests\nrequests.post('https://api.example.com/other', data=x)\n"),
        ("a.js", "fetch('https://api.example.com/other');\n"),
        ("a.sh", "curl -sS https://api.example.com/other\n"),
    ],
)
def test_another_call_to_an_address_the_project_has_says_nothing(tmp_path, file, call):
    has = {"b.js": "fetch('https://api.example.com/one');\n", file: "\n"}
    assert moves(tmp_path, has, {**has, file: call}) == []
    (tmp_path / "new").mkdir()
    assert moves(tmp_path / "new", has, {**has, file: call.replace("api.", "more.")}) == [["net-out", "new"]]
