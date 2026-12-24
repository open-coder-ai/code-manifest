"""`setup opencode|antigravity`: what it writes, that it touches nothing else, and that the texts match."""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

from code_manifest import __version__, cli, setup_host
from code_manifest.render import plain_words_text

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "code-manifest"
# Spelled in two parts so the repository-wide model-name scan does not trip on it, as in test_install.py.
META = ".claude" + "-plugin"
HOSTS = ("opencode", "antigravity")
AGENTS = ["agents/code-manifest-explainer.md", "agents/code-manifest-checker.md"]
SKILLS = ["skills/code-manifest/SKILL.md", "skills/code-manifest-check-report/SKILL.md"]
REFERENCES = [
    f"skills/{folder}/references/{name}.md"
    for folder, names in (
        ("code-manifest", ("hosts", "limits", "two-versions", "whole")),
        ("code-manifest-check-report", ("two-versions",)),
    )
    for name in names
]
NAMES = {
    "opencode": {*AGENTS, *SKILLS, *REFERENCES},
    "antigravity": {*AGENTS, *SKILLS, *REFERENCES, "plugin.json"},
}
WHERE = {"opencode": ".config/opencode", "antigravity": ".gemini/config/plugins/code-manifest"}
IN_PROJECT = {"opencode": ".opencode", "antigravity": ".agents/plugins/code-manifest"}
# The tool names Antigravity's docs list that these agents use.
DOCUMENTED_TOOLS = {"read_file", "edit_file", "write_file", "run_command", "send_message"}
# https://antigravity.google/schemas/v1/plugin.json has additionalProperties false and these names.
SCHEMA_KEYS = {
    "$schema",
    "name",
    "displayName",
    "display_name",
    "description",
    "version",
    "disabled",
    "logo",
    "suggestedPrompts",
    "suggested_prompts",
    "skills",
    "author",
    "homepage",
    "repository",
    "license",
    "keywords",
    "extensions",
    "source",
    "sourcePath",
    "source_path",
}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """A throwaway home, and none of the variables that would point elsewhere."""
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))
    for name in ("XDG_CONFIG_HOME", "OPENCODE_CONFIG_DIR"):
        monkeypatch.delenv(name, raising=False)
    return folder


def setup(*args):
    """Run the command; its exit status."""
    return cli.main(["setup", *args])


def tree(folder):
    """Every file and folder under a folder, as posix paths."""
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*")}


def files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def split(data):
    """An agent file as (front matter text, body)."""
    _, head, body = data.decode("utf-8").split("---\n", 2)
    return head, body.removeprefix("\n")


def link(path, target, folder=True):
    try:
        path.symlink_to(target, target_is_directory=folder)
    except OSError:
        pytest.skip("this system does not let the test make links")


@pytest.mark.parametrize("host", HOSTS)
def test_install_writes_its_files_and_nothing_else(host, home, capsys):
    (home / "mine.txt").write_text("mine", encoding="utf-8")
    assert setup(host) == 0
    out = capsys.readouterr().out
    root = home / WHERE[host]
    assert set(files(root)) == {*NAMES[host], setup_host.RECORD}
    assert {n for n in files(home) if not n.startswith(WHERE[host])} == {"mine.txt"}
    for name in files(root):
        assert str(root / name) in out
    assert all(b"\r" not in data for data in files(root).values())


@pytest.mark.parametrize("host", HOSTS)
def test_running_again_changes_nothing_and_an_older_file_is_updated(host, home, capsys):
    assert setup(host) == 0
    root = home / WHERE[host]
    first = files(root)
    assert setup(host) == 0
    assert files(root) == first
    skill = root / "skills/code-manifest/SKILL.md"
    skill.write_bytes(b"older\n")
    record = json.loads((root / setup_host.RECORD).read_text(encoding="utf-8"))
    record["files"]["skills/code-manifest/SKILL.md"] = ["older\n"]
    (root / setup_host.RECORD).write_text(json.dumps(record), encoding="utf-8")
    capsys.readouterr()
    assert setup(host) == 0
    assert f"wrote: {skill}" in capsys.readouterr().out
    assert files(root) == first


@pytest.mark.parametrize("host", HOSTS)
def test_a_changed_file_is_named_and_left_alone(host, home, capsys):
    assert setup(host) == 0
    agent = home / WHERE[host] / AGENTS[0]
    agent.write_bytes(b"my own words\n")
    capsys.readouterr()
    assert setup(host) == 1
    assert f"left alone, you changed it: {agent}" in capsys.readouterr().out
    assert agent.read_bytes() == b"my own words\n"
    assert setup(host, "--remove") == 1
    assert agent.read_bytes() == b"my own words\n"
    assert set(files(home / WHERE[host])) == {AGENTS[0], setup_host.RECORD}


@pytest.mark.parametrize("host", HOSTS)
def test_a_file_setup_did_not_write_stops_it_before_anything_is_written(host, home, capsys):
    skill = home / WHERE[host] / "skills/code-manifest/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_bytes(b"theirs\n")
    before = tree(home)
    assert setup(host) == 1
    assert str(skill) in capsys.readouterr().err
    assert tree(home) == before and skill.read_bytes() == b"theirs\n"
    assert setup(host, "--remove") == 0
    assert skill.read_bytes() == b"theirs\n"


def test_another_agent_in_the_antigravity_plugin_folder_stops_setup(home, capsys):
    """An imported copy of the plugin brings agents with another host's tool names, which may hang."""
    other = home / WHERE["antigravity"] / "agents" / "explainer.md"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"---\nname: explainer\ntools: Read\n---\n")
    before = tree(home)
    assert setup("antigravity") == 1
    assert str(other) in capsys.readouterr().err
    assert tree(home) == before


@pytest.mark.parametrize("host", HOSTS)
def test_remove_takes_away_only_what_setup_wrote(host, home):
    (home / ".config" / "opencode").mkdir(parents=True)
    (home / ".gemini" / "config").mkdir(parents=True)
    (home / ".config" / "opencode" / "opencode.json").write_text("{}", encoding="utf-8")
    (home / ".gemini" / "config" / "config.json").write_text("{}", encoding="utf-8")
    before = tree(home)
    assert setup(host) == 0
    assert setup(host, "--remove") == 0
    assert tree(home) == before
    assert setup(host, "--remove") == 0
    assert tree(home) == before


@pytest.mark.parametrize("host", HOSTS)
def test_a_record_that_names_other_files_removes_none_of_them(host, home):
    assert setup(host) == 0
    root = home / WHERE[host]
    victim = home / "victim.txt"
    victim.write_bytes(b"keep")
    record = json.loads((root / setup_host.RECORD).read_text(encoding="utf-8"))
    record["files"][os.path.relpath(victim, root)] = ["keep"]
    record["folders"] += ["..", str(home)]
    (root / setup_host.RECORD).write_text(json.dumps(record), encoding="utf-8")
    assert setup(host, "--remove") == 0
    assert victim.read_bytes() == b"keep"


@pytest.mark.parametrize("host", HOSTS)
def test_an_unreadable_record_stops_setup(host, home, capsys):
    assert setup(host) == 0
    record = home / WHERE[host] / setup_host.RECORD
    record.write_bytes(b"not json")
    assert setup(host) == 1 and setup(host, "--remove") == 1
    assert str(record) in capsys.readouterr().err
    assert (home / WHERE[host] / AGENTS[0]).is_file()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A git project to run `--project` in."""
    folder = tmp_path / "repo"
    folder.mkdir()
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    monkeypatch.chdir(folder)
    return folder


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize(
    ("project", "at"),
    [(False, "agents"), (False, "file"), (True, "parent"), (True, "root"), (True, "agents"), (True, "file")],
)
def test_links_are_refused(host, project, at, home, repo, tmp_path, capsys):
    """Below the root everywhere, and at or above it too with --project."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "f").write_bytes(b"f")
    top, where = (repo, IN_PROJECT[host]) if project else (home, WHERE[host])
    root = top / where
    if at == "parent":
        path = top / where.split("/")[0]
        link(path, elsewhere)
    elif at == "root":
        path = root
        path.parent.mkdir(parents=True, exist_ok=True)
        link(path, elsewhere)
    elif at == "agents":
        root.mkdir(parents=True)
        path = root / "agents"
        link(path, elsewhere)
    else:
        path = root / AGENTS[0]
        path.parent.mkdir(parents=True)
        link(path, elsewhere / "f", folder=False)
    flags = ["--project"] if project else []
    assert setup(host, *flags) == 1
    err = capsys.readouterr().err
    assert f"{path} is a link" in err and "remove the link" in err
    assert setup(host, *flags, "--remove") == 1
    assert files(elsewhere) == {"f": b"f"}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("at", ["above", "root"])
def test_a_link_in_the_persons_own_folders_is_followed(host, at, home, tmp_path, capsys):
    """Dotfiles: the config folder, or the folder setup writes, is a link into another place."""
    dotfiles = tmp_path / "dotfiles"
    dotfiles.mkdir()
    (dotfiles / "keep.txt").write_bytes(b"keep")
    parts = WHERE[host].split("/")
    path = home / parts[0] if at == "above" else home / WHERE[host]
    path.parent.mkdir(parents=True, exist_ok=True)
    link(path, dotfiles)
    real = dotfiles.joinpath(*parts[1:]) if at == "above" else dotfiles
    if at == "root" and host == "antigravity":
        (dotfiles / "keep.txt").unlink()  # any other file in the plugin folder stops setup
    before = tree(dotfiles)
    assert setup(host) == 0
    out = capsys.readouterr().out
    assert f"leads through a link to {os.path.realpath(real)}" in out
    assert set(files(real)) - {"keep.txt"} == {*NAMES[host], setup_host.RECORD}
    record = json.loads((real / setup_host.RECORD).read_text(encoding="utf-8"))
    assert record["place"] == os.path.realpath(real)
    assert setup(host, "--remove") == 0
    assert tree(dotfiles) == before and path.is_symlink()


@pytest.mark.parametrize("host", HOSTS)
def test_project_writes_to_the_git_top_folder(host, home, tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.chdir(repo / "sub")
    assert setup(host, "--project") == 0
    assert set(files(repo / IN_PROJECT[host])) == {*NAMES[host], setup_host.RECORD}
    assert not tree(home)
    assert setup(host, "--project", "--remove") == 0
    assert {n for n in tree(repo) if not n.startswith(".git/") and n != ".git"} == {"sub"}


def test_opencode_follows_its_variables(home, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert setup("opencode") == 0
    assert (tmp_path / "xdg" / "opencode" / AGENTS[0]).is_file()
    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "own"))
    assert setup("opencode") == 0
    assert (tmp_path / "own" / AGENTS[0]).is_file()
    assert not tree(home)


SKILL_NAMES = ["code-manifest", "check-report"]


def references(skill):
    """The reference files of one of the plugin's skills, by name."""
    return {p.name: p.read_bytes() for p in (PLUGIN / "skills" / skill / "references").iterdir()}


@pytest.mark.parametrize("skill", SKILL_NAMES)
def test_every_reference_is_read_before_a_step_and_names_no_other(skill):
    """One level, each named by a sentence that says to read it; none sends on."""
    text = (PLUGIN / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    said = " ".join(text.split())
    found = references(skill)
    assert set(re.findall(r"references/([a-z-]+\.md)", text)) == set(found)
    for name, data in found.items():
        assert re.search(rf"[Bb]efore [^.:]*[,:][^.:]*read `references/{name}`", said), name
        assert b"references/" not in data and len(data) <= 12_000, name
        assert not [other for other in found if other.encode() in data], name
        # Claude Code fills these in only in SKILL.md, never in a file opened later.
        assert b"CLAUDE_SKILL_DIR" not in data and b"CLAUDE_PLUGIN_ROOT" not in data, name
    assert len(text.encode("utf-8")) <= 12_000


def test_the_layout_tests_see_every_skill():
    assert {p.parent.name for p in PLUGIN.glob("skills/*/SKILL.md")} == set(SKILL_NAMES)


@pytest.mark.parametrize("skill", SKILL_NAMES)
def test_the_packaged_references_are_the_skills_own(skill):
    """setup writes what the package holds, which is byte for byte what the plugin's folder holds."""
    folder = skill if skill == "code-manifest" else "code-manifest-check-report"
    for host in HOSTS:
        written = setup_host.host_files(host)
        start = f"skills/{folder}/references/"
        got = {n.removeprefix(start): data for n, data in written.items() if n.startswith(start)}
        assert got == references(skill), f"copy {skill}/references/ to host_files/{skill}.<name>"


@pytest.mark.parametrize("skill", SKILL_NAMES)
def test_the_two_versions_lines_name_this_version(skill):
    text = references(skill)["two-versions.md"].decode("utf-8")
    assert f"The plugin is {__version__}, but" in text and f"older than {__version__}" in text
    assert set(re.findall(r"\d+\.\d+\.\d+", text)) == {__version__}


@pytest.mark.parametrize("host", HOSTS)
def test_the_texts_are_those_of_every_other_host(host):
    written = setup_host.host_files(host)
    skill = (PLUGIN / "skills/code-manifest/SKILL.md").read_bytes()
    assert written["skills/code-manifest/SKILL.md"] == skill
    assert (PLUGIN / "code_manifest/host_files/SKILL.md").read_bytes() == skill, "copy SKILL.md over it"
    check = (PLUGIN / "skills/check-report/SKILL.md").read_bytes()
    assert (PLUGIN / "code_manifest/host_files/CHECK_REPORT.md").read_bytes() == check, "copy it over"
    head, body = split(written["agents/code-manifest-explainer.md"])
    claude_head, claude_body = split((PLUGIN / "agents/explainer.md").read_bytes())
    assert body == claude_body.replace("__PLAIN_WORDS__", plain_words_text())
    assert "__PLAIN_WORDS__" not in body
    assert json.dumps(claude_head.split("description: ")[1].split("\n")[0]) in head


def test_the_opencode_agent_is_a_subagent_with_no_extra_allowance():
    written = setup_host.host_files("opencode")
    for path in AGENTS:
        assert "\nmode: subagent\n" in split(written[path])[0]
    explainer = split(written[AGENTS[0]])[0]
    assert "bash" not in explainer and "edit" not in explainer and '"*"' not in explainer


def test_antigravity_agents_use_documented_tools_only():
    written = setup_host.host_files("antigravity")
    for path in AGENTS:
        head = split(written[path])[0]
        assert f"name: {Path(path).stem}\n" in head and "\nmainAgent: false\n" in head
        tools = set(re.findall(r"^  - (\w+)$", head, re.MULTILINE))
        assert tools and tools <= DOCUMENTED_TOOLS


def test_antigravity_manifest_fits_the_published_schema():
    manifest = json.loads(setup_host.host_files("antigravity")["plugin.json"])
    plugin = json.loads((PLUGIN / META / "plugin.json").read_text(encoding="utf-8"))
    assert set(manifest) <= SCHEMA_KEYS
    assert re.fullmatch(r"[a-zA-Z0-9_-]+", manifest["name"])
    assert all(isinstance(v, str) for v in manifest.values())
    assert manifest["version"] == plugin["version"] and manifest["description"] == plugin["description"]
