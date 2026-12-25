"""The same thing in another layout is not new or gone, and a call split over lines is seen."""

import pytest
from doors_in_memory import found, moves

SAME = {
    "a formatter splits a fetch": (
        "a.ts",
        "export const f = (o) => fetch('https://api.example.com/v1', { method: 'POST', body: o });\n",
        "export const f = (o) =>\n  fetch(\n    'https://api.example.com/v1',\n    { method: 'POST', body: o },\n  );\n",
    ),
    "a formatter changes quotes": (
        "a.ts",
        "export const f = () => fetch('https://api.example.com/v1');\n",
        'export const f = () => fetch("https://api.example.com/v1");\n',
    ),
    "curl over lines": (
        "a.sh",
        "curl -sS -H 'Accept: text/plain' https://api.example.com/v1\n",
        'curl -sS \\\n  -H "Accept: text/plain" \\\n  https://api.example.com/v1\n',
    ),
    "install over lines": (
        "Dockerfile",
        "FROM debian:13\nRUN apt-get install -y curl git\n",
        "FROM debian:13\nRUN apt-get install -y \\\n    curl \\\n    git\n",
    ),
    "a Go call put into an if": (
        "a.go",
        "func A(u string) {\n\tr, err := http.Get(u)\n\tuse(r, err)\n}\n",
        "func A(u string) {\n\tif r, err := http.Get(u); err == nil {\n\t\tuse(r, err)\n\t}\n}\n",
    ),
    "settings written on more lines": (
        ".claude/settings.json",
        '{"permissions": {"deny": ["Read(.env)"]}}\n',
        '{\n  "permissions": {\n    "deny": [\n      "Read(.env)"\n    ]\n  }\n}\n',
    ),
}
SPLIT = {
    "fetch": ("a.ts", "f(1);\n", "f(1);\nawait fetch(\n  'https://api.example.com/v1',\n);\n", "net-out"),
    "curl": ("a.sh", "set -e\n", "set -e\ncurl -sS \\\n  https://api.example.com/v1\n", "net-out"),
    "piped": ("a.sh", "set -e\n", "set -e\ncurl -fsSL https://get.example.com/i |\n  sh\n", "download-run"),
}


@pytest.mark.parametrize("name", SAME)
def test_a_change_of_layout_says_nothing(tmp_path, name):
    file, before, after = SAME[name]
    assert moves(tmp_path, {file: before}, {file: after}) == []


@pytest.mark.parametrize("name", SPLIT)
def test_a_split_call_is_seen(tmp_path, name):
    file, before, after, door = SPLIT[name]
    assert moves(tmp_path, {file: before}, {file: after}) == [[door, "new"]]


def test_the_same_call_to_another_address_is_still_new(tmp_path):
    before = "await fetch(\n  'https://api.example.com/v1',\n);\n"
    got = found(tmp_path, {"a.ts": before}, {"a.ts": before.replace("api.example", "other.example")})
    assert ("new", "other.example.com") in {(d["move"], d["says"].split(": ")[-1]) for d in got}
