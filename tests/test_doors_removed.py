"""A safety line that is taken out is said; one that moves or stays is not."""

import pytest
from test_doors import found, moves

HOOK = "import hmac\n\n\ndef hook(body, sig, want):\n    if not hmac.compare_digest(want, sig):\n        raise PermissionError\n    return body\n"
BARE = "import hmac\n\n\ndef hook(body, sig, want):\n    return body\n"
SH = "#!/bin/sh\nset -e\nmake fetch\n"
CASES = {
    "a signature comparison": ("app/hook.py", HOOK, BARE, "takes out a signature check"),
    "a permission decorator": (
        "app/v.py",
        "@login_required\ndef page(r):\n    return r\n",
        "def page(r):\n    return r\n",
        "takes out a permission check",
    ),
    "a checksum": ("ci/get.sh", SH + "sha256sum -c tool.sha256\n", SH, "takes out a checksum check"),
    "a signature of a file": (
        "ci/get.sh",
        SH + "gpg --verify tool.sig tool\n",
        SH,
        "takes out a signature check",
    ),
    "the image's user": (
        "Dockerfile",
        "FROM debian:13\nUSER app\n",
        "FROM debian:13\n",
        "takes out the image's change to a user without root rights",
    ),
    "a comparison in JavaScript": (
        "src/a.js",
        "ok(crypto.timingSafeEqual(a, b));\n",
        "ok(a === b);\n",
        "takes out a signature check",
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_the_removed_line_is_said(tmp_path, name):
    file, before, after, says = CASES[name]
    rows = [(d["door"], d["move"], d["says"]) for d in found(tmp_path, {file: before}, {file: after})]
    assert ("check-off", "gone", says) in rows


@pytest.mark.parametrize("name", CASES)
def test_a_safety_line_that_moves_is_quiet(tmp_path, name):
    file, before, _, _ = CASES[name]
    other = (
        file.replace("get", "fetch").replace("hook", "web").replace("v.py", "w.py").replace("a.js", "b.js")
    )
    other = "ops/Dockerfile" if file == "Dockerfile" else other
    assert moves(tmp_path, {file: before}, {file: "\n", other: before + "\n"}) == []


def test_a_user_that_only_changes_its_name_is_quiet(tmp_path):
    before = "FROM debian:13\nUSER app\n"
    assert moves(tmp_path, {"Dockerfile": before}, {"Dockerfile": before.replace("app", "web")}) == []
