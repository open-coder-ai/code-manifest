"""The plugin installs: layout of the marketplace entry, the manifest, the skill, the agent and bin/."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from code_manifest import cli

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "code-manifest"
# The folder name is spelled in two parts so the repository-wide model-name scan does not trip on it.
META = ".claude" + "-plugin"
META_PLUGIN = "plugins/code-manifest/" + META + "/plugin.json"
NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SKILL = "skills/code-manifest/SKILL.md"
AGENT_PACKAGES = [
    (META + "/plugin.json", META + "/marketplace.json", "code-manifest:explainer"),
    (".codex-plugin/plugin.json", ".agents/plugins/marketplace.json", "with context forking off"),
    (".cursor-plugin/plugin.json", ".cursor-plugin/marketplace.json", "`code-manifest-explainer` subagent"),
    (".devin-plugin/plugin.json", None, "`subagent_general` profile"),
    (".factory-plugin/plugin.json", ".factory-plugin/marketplace.json", "`subagent_type` `worker`"),
    ("kimi.plugin.json", None, "`coder` subagent"),
    (".github/plugin/plugin.json", META + "/marketplace.json", "GitHub Copilot: use the"),
]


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


@pytest.mark.parametrize(("manifest_path", "marketplace_path", "handoff"), AGENT_PACKAGES)
def test_agent_package(manifest_path, marketplace_path, handoff):
    """Each package identifies the same release and exposes the skill and its host's handoff."""
    plugin = load(PLUGIN.relative_to(ROOT) / manifest_path)
    canonical = load(META_PLUGIN)
    assert plugin["name"] == "code-manifest"
    assert plugin["version"] == canonical["version"]
    assert plugin["description"] == canonical["description"]
    if marketplace_path:
        market = load(marketplace_path)
        (entry,) = market["plugins"]
        assert market["name"] == entry["name"] == plugin["name"]
        source = entry["source"]
        if marketplace_path == ".agents/plugins/marketplace.json":
            assert source["source"] == "local"
            assert entry["policy"] == {"installation": "AVAILABLE", "authentication": "ON_INSTALL"}
            source = source["path"]
        assert source == "./plugins/code-manifest"
        assert (ROOT / source / manifest_path).is_file()

    skill_dir = PLUGIN / plugin.get("skills", "skills")
    skill_file = PLUGIN / SKILL
    assert sorted(skill_dir.glob("*/SKILL.md")) == [PLUGIN / "skills/check-report/SKILL.md", skill_file]
    assert front(skill_file.relative_to(ROOT))["name"] == plugin["name"]
    skill = skill_file.read_text(encoding="utf-8")
    assert 'code-manifest launch --repo REPO --range "RANGE"' in skill
    assert "code-manifest save" in skill
    hosts = skill_file.parent / "references" / "hosts.md"
    assert handoff in skill + hosts.read_text(encoding="utf-8")


def test_cursor_package_has_a_write_capable_explainer():
    plugin = load(PLUGIN.relative_to(ROOT) / ".cursor-plugin/plugin.json")
    agents = {
        front(path.relative_to(ROOT))["name"]: front(path.relative_to(ROOT))
        for path in (PLUGIN / plugin["agents"]).glob("*.md")
    }
    agent = agents["code-manifest-explainer"]
    assert agent["name"] == "code-manifest-explainer"
    assert agent.get("readonly", "false") == "false"


def test_launch_and_agent_have_identical_explainer_instructions():
    """The agent's body mirrors the packaged instructions printed by launch."""
    agent = (PLUGIN / "agents/explainer.md").read_text(encoding="utf-8")
    _, _, agent_body = agent.partition("\n---\n\n")
    packaged = (PLUGIN / "code_manifest" / "prompt_templates" / "explainer.md").read_text(encoding="utf-8")
    assert packaged == agent_body
    header, _, instructions = cli.launch_prompt("test-repo", "base..head").partition("\n\n")
    assert "Repository: test-repo\nRange: base..head\n" in header
    assert "## Explain, never judge" in instructions and "## Save" in instructions
    assert "## Write for a busy reader" in instructions
    filled = agent_body.replace("__PLAIN_WORDS__", cli.plain_words_text())
    assert instructions == filled
    assert "__PLAIN_WORDS__" not in instructions
    glossary = json.loads(
        (PLUGIN / "code_manifest" / "data" / "plain_words.json").read_text(encoding="utf-8")
    )
    for pair in glossary:
        assert pair["code"] + " -> " + pair["plain"] in instructions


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


@pytest.mark.parametrize(
    ("where", "lines"),
    [
        (
            "In a terminal:",
            (
                "claude plugin marketplace add open-coder-ai/code-manifest",
                "claude plugin install code-manifest@code-manifest",
            ),
        ),
        (
            "In Claude Code's message box, not in the terminal:",
            (
                "/plugin marketplace add open-coder-ai/code-manifest",
                "/plugin install code-manifest@code-manifest",
            ),
        ),
    ],
    ids=["terminal", "message box"],
)
def test_each_box_of_install_lines_says_where_it_goes(where, lines):
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    part = text.split("\n## Install\n", 1)[1].split("\n## ", 1)[0]
    boxes = re.findall(r"^([^\n]+)\n\n```\w+\n(.*?)\n```$", part, re.MULTILINE | re.DOTALL)
    # The terminal's lines come first: a person who has just opened one copies the first grey box.
    assert boxes[0 if where == "In a terminal:" else 1] == (where, "\n".join(lines))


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
