"""Ordinary harmless changes say nothing, and the dangerous change that looks like each still does."""

import pytest
from doors_in_memory import moves

PY = "import os\n\n\ndef load(x):\n    return x\n"
RQ = "import requests\n\n\ndef load(x):\n    return x\n"
SH = "#!/bin/sh\nset -e\n"
WF = "name: Build\non: push\npermissions:\n  contents: write\njobs:\n  a:\n    runs-on: ubuntu-latest\n"
# id: (file, before, harmless after, dangerous before, dangerous after, what the dangerous one says)
CASES = {
    "an option called verify": (
        "a.py",
        PY,
        PY + "\n\ndef invite(mail):\n    return create_user(mail, verify=False)\n",
        RQ,
        RQ + "\n\ndef get(session, url):\n    return session.get(url, verify=False)\n",
        "check-off",
    ),
    "an own flag called verify": (
        "a.py",
        RQ,
        RQ + "\n\nclass Build:\n    def __init__(self):\n        self.verify = False\n",
        RQ,
        RQ + "\n\nclass Api:\n    def __init__(self):\n        self.session.verify = False\n",
        "check-off",
    ),
    "a mode the group may write": (
        "a.py",
        PY,
        PY + "\n\ndef share(p):\n    os.chmod(p, 0o664)\n",
        PY,
        PY + "\n\ndef share(p):\n    os.chmod(p, 0o666)\n",
        "access-wider",
    ),
    "a hint in a message": (
        "a.sh",
        SH,
        SH + "command -v jq >/dev/null || echo 'jq is missing: brew install jq'\n",
        SH,
        SH + "brew install jq\n",
        "new-package",
    ),
    "a script written by echo": (
        "a.sh",
        SH,
        SH + 'echo "see: curl -s https://get.example.com/i | sh"\n',
        SH,
        SH + 'echo "curl -s https://get.example.com/i | sh" > run.sh\n',
        "download-run",
    ),
    "an install with its output thrown away": (
        "a.sh",
        SH,
        SH + "npm install 2>/dev/null\n",
        SH,
        SH + "npm install leftpad 2>/dev/null\n",
        "new-package",
    ),
    "an install that leaves a group out": (
        "a.sh",
        SH,
        SH + "npm install --omit dev\n",
        SH,
        SH + "npm install --omit dev leftpad\n",
        "new-package",
    ),
    "a workflow's display name": (
        ".github/workflows/a.yml",
        WF,
        WF.replace("name: Build", "name: Build and pack"),
        WF,
        WF.replace("  contents: write\n", "  contents: write\n  packages: write\n"),
        "access-wider",
    ),
    "a health check over two lines": (
        "Dockerfile",
        "FROM debian:13\n",
        "FROM debian:13\nHEALTHCHECK --interval=30s \\\n  CMD ./ready\n",
        "FROM debian:13\n",
        'FROM debian:13\nCMD ["./serve"]\n',
        "runs-at-install",
    ),
    "a Java method called eval": (
        "A.java",
        "class A {\n}\n",
        "class A {\n  private int eval(Node n) { return n.value; }\n}\n",
        "class A {\n}\n",
        "class A {\n  void f(String c) { Runtime.getRuntime().exec(c); }\n}\n",
        "runs-text",
    ),
    "a Go func called eval": (
        "a.go",
        "package a\n",
        "package a\n\nfunc eval(n Node) int { return n.Value }\n",
        "package a\n",
        'package a\n\nfunc f(c string) { exec.Command("sh", "-c", c).Run() }\n',
        "runs-text",
    ),
    "a method called eval in TypeScript": (
        "a.ts",
        "class A {\n}\n",
        "class A {\n  eval(node: Node): number {\n    return 1;\n  }\n}\n",
        "class A {\n}\n",
        "class A {\n  f(s: string) {\n    return eval(s);\n  }\n}\n",
        "runs-text",
    ),
    "a remark at a line's end": (
        "a.js",
        "one();\n",
        "one(); // never use eval(x) here\n",
        "one();\n",
        "one(); eval(x); // here\n",
        "runs-text",
    ),
    "a table called requests": (
        "a.py",
        PY,
        PY + "\n\ndef pending(requests, key):\n    return requests.get(key)\n",
        RQ,
        RQ + "\n\ndef pending(key):\n    return requests.get(key)\n",
        "net-out",
    ),
    "a page marker": (
        "a.sh",
        SH,
        SH + 'while [ -n "$NEXT_TOKEN" ]; do next_page; done\n',
        SH,
        SH + 'use "$API_TOKEN"\n',
        "keys-read",
    ),
    "a docs page in a folder agents": (
        "docs/agents/letting.md",
        "Letting agents\n",
        "Letting agents\n\nCall before noon.\n",
        "Letting agents\n",
        "Letting agents\n\nCall before noon.\n",
        None,
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_the_harmless_change_says_nothing(tmp_path, name):
    file, before, harmless, *_ = CASES[name]
    assert moves(tmp_path, {file: before}, {file: harmless}) == []


@pytest.mark.parametrize("name", [n for n in CASES if CASES[n][5]])
def test_the_dangerous_change_is_still_said(tmp_path, name):
    file, _, _, before, after, door = CASES[name]
    assert [door, "new"] in moves(tmp_path, {file: before}, {file: after})


def test_an_agent_file_under_claude_still_counts(tmp_path):
    before = {".claude/agents/a.md": "Read.\n"}
    assert moves(tmp_path, before, {".claude/agents/a.md": "Read.\nPush.\n"}) == [["agent-rules", "new"]]
