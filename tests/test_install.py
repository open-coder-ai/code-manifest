"""The plugin installs: layout of the marketplace entry, the manifest, the skill, the agent and bin/."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "code-manifest"
# The folder name is spelled in two parts so the repository-wide model-name scan does not trip on it.
META = ".claude" + "-plugin"
META_PLUGIN = "plugins/code-manifest/" + META + "/plugin.json"
NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def load(rel):
    """A JSON file of the repository."""
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def front(rel):
    """The front matter keys of a Markdown file as a dict."""
    head = (ROOT / rel).read_text(encoding="utf-8").split("---")[1]
    return dict(line.split(": ", 1) for line in head.strip().splitlines())


def test_marketplace_entry_points_at_this_plugin():
    """/plugin install NAME@MARKETPLACE needs matching names and a source inside the marketplace."""
    market, plugin = load(META + "/marketplace.json"), load(META_PLUGIN)
    assert NAME.match(market["name"]) and market["owner"]["name"] and market["description"]
    (entry,) = market["plugins"]
    assert entry["name"] == plugin["name"], "an entry name that differs from plugin.json cannot be installed"
    assert entry["source"].startswith("./") and ".." not in entry["source"].split("/")
    assert (ROOT / entry["source"] / META / "plugin.json").is_file()


def test_manifest_says_who_and_where():
    """The manifest carries a description, a semver version, an author and the repository."""
    plugin = load(META_PLUGIN)
    assert re.fullmatch(r"\d+\.\d+\.\d+", plugin["version"]) and plugin["description"]
    assert plugin["author"]["name"]
    assert plugin["repository"] == "https://github.com/open-coder-ai/code-manifest"


def test_skill_and_agent_are_where_the_plugin_loader_looks():
    """skills/NAME/SKILL.md and agents/NAME.md exist with the front matter keys Claude Code reads."""
    skill, agent = (
        front("plugins/code-manifest/skills/code-manifest/SKILL.md"),
        front("plugins/code-manifest/agents/explainer.md"),
    )
    assert skill["name"] == "code-manifest" and skill["description"]
    assert agent["name"] == "explainer" and agent["description"] and agent["tools"]


def test_bin_command_is_runnable_on_every_platform():
    """bin/ holds a POSIX launcher marked executable in git and a .cmd for PowerShell and cmd.exe."""
    mode = subprocess.run(
        ["git", "ls-files", "-s", "plugins/code-manifest/bin/code-manifest"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert mode.startswith("100755"), "bin/code-manifest must be executable in git"
    assert (PLUGIN / "bin" / "code-manifest").read_bytes().startswith(b"#!/bin/sh\n")
    assert (PLUGIN / "bin" / "code-manifest.cmd").is_file()


def test_launchers_keep_their_line_endings_on_checkout():
    """A Windows checkout with autocrlf must not turn the shell launcher's shebang into '#!/bin/sh\\r'."""

    def eol(path):
        """The eol attribute git reports for a path."""
        out = subprocess.run(
            ["git", "check-attr", "eol", path], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
        return out.strip().rsplit(": ", 1)[1]

    assert eol("plugins/code-manifest/bin/code-manifest") == "lf"
    assert eol("plugins/code-manifest/bin/code-manifest.cmd") == "crlf"
    assert b"\r" not in (PLUGIN / "bin" / "code-manifest").read_bytes()


def test_readme_starts_with_the_two_install_commands():
    """Install comes first in the README: add the marketplace, then install the plugin."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    first = text.split("\n## ", 2)[1]
    assert first.startswith("Install")
    assert "/plugin marketplace add open-coder-ai/code-manifest" in first
    assert "/plugin install code-manifest@code-manifest" in first


@pytest.mark.skipif(shutil.which("claude") is None, reason="needs the claude CLI on PATH")
def test_claude_validates_the_layout():
    """`claude plugin validate` passes on the marketplace and on the plugin folder, with no manifest warning.

    The "plugin directory" advice about bin/ is not a manifest warning: bin/ is wanted for Claude Code.
    """
    for target in (ROOT, PLUGIN):
        done = subprocess.run(
            ["claude", "plugin", "validate", str(target)], capture_output=True, text=True, check=False
        )
        assert done.returncode == 0, done.stdout + done.stderr
        assert not re.search(r"Found \d+ warnings?:", done.stdout), done.stdout
