"""No second agent reads a report: nothing starts one, old callers are told so, old reports still open."""

import json
import re
import subprocess
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from code_manifest import cli, setup_host
from code_manifest.render import render

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "code-manifest"
SKILL = PLUGIN / "skills" / "code-manifest" / "SKILL.md"
# The second agent by any name a host file or a page of ours used. "The reader" and "a busy reader"
# alone are the person, so neither is matched.
SECOND = re.compile(
    r"reader[-\s]+(?:prompt|agent|check|notes|rounds?)|code-manifest[:-]reader|"
    r"(?:fresh|named|last)\s+reader\b|you\s+are\s+the\s+reader\b|start\s+the\s+reader\b|"
    r"second\s+(?:agent|reader)",
    re.IGNORECASE,
)
OLD_AGENT = "agents/code-manifest-reader.md"


def host_texts() -> dict[str, str]:
    """Every text a host or a person reads: the plugin's prose and manifests, and the project's pages."""
    paths = [p for p in PLUGIN.rglob("*") if p.suffix in (".md", ".json", ".txt")]
    paths += [ROOT / "README.md", ROOT / "SECURITY.md", ROOT / "ui" / "index.html"]
    paths += sorted(ROOT.glob(".*/**/marketplace.json"))
    texts = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8") for p in paths}
    del texts["plugins/code-manifest/code_manifest/data/messages.json"]  # it says the step is gone
    for host in ("opencode", "antigravity"):
        for name, data in setup_host.host_files(host).items():
            texts[f"setup {host}: {name}"] = data.decode("utf-8")
    return texts


def test_no_host_file_names_a_reader():
    texts = host_texts()
    named = {name: SECOND.findall(text) for name, text in texts.items() if SECOND.search(text)}
    assert not named
    assert not [name for name in texts if "reader" in name.rsplit("/", 1)[-1]]


def test_the_skill_runs_from_launch_to_the_shown_report_without_one():
    skill = SKILL.read_text(encoding="utf-8")
    steps = [int(n) for n in re.findall(r"^(\d)\. ", skill, re.MULTILINE)]
    assert steps == [1, 2, 3, 4, 5]
    last = skill.split("\n5. ")[1].split("\n## ")[0]
    assert "one-line summary" in last and "code-manifest-report.html" in last
    commands = set(re.findall(r"`code-manifest ([a-z-]+)", skill))
    assert commands == {"launch", "save", "usage", "finish"}
    for gone in ("reader", "--continue", "--round"):
        assert gone not in skill, gone


def test_the_explainer_keeps_what_the_second_reading_checked():
    prompt = " ".join(cli.launch_prompt("r", "a..b").split())
    assert "Put risk first" in prompt
    assert "Write no words that contradict the conditions and outcomes you list." in prompt
    assert "sentences of up to 20 words" in prompt and "under 20 words" not in prompt


@pytest.mark.parametrize("args", [[], ["--round", "1"], ["--round", "3"]])
def test_reader_prompt_says_in_one_line_that_the_step_is_gone(tmp_path, capsys, args):
    """A skill of an earlier version, still running, asks for it, in a repository or not."""
    for repo in (tmp_path, tmp_path / "no-such-folder"):
        assert cli.main(["reader-prompt", "--repo", str(repo), *args]) == 0
        out = capsys.readouterr()
        assert out.err == ""
        assert out.out.count("\n") == 1
        assert "step is gone" in out.out and "show the report" in out.out
    assert not list(tmp_path.iterdir())


def test_a_report_that_carries_reader_notes_still_opens():
    """An older version could end with notes left over; a report holding them shows what it says."""
    report = json.loads((ROOT / "tests" / "fixtures" / "explain.report.json").read_text(encoding="utf-8"))
    note = "The summary names no risk."
    report["sections"] = [{"type": "text", "heading": "Reader notes not resolved", "text": note}]
    page = BeautifulSoup(render(report), "html.parser").get_text(" ")
    assert "Reader notes not resolved" in page and note in page


@pytest.mark.parametrize("host", ["opencode", "antigravity"])
@pytest.mark.parametrize("edited", [False, True], ids=["as-written", "edited"])
def test_setup_takes_away_the_agent_an_earlier_version_wrote(tmp_path, capsys, host, edited):
    """An update drops the file it wrote; one the person changed stays and is named."""
    base, root = tmp_path, tmp_path / "root"
    assert setup_host.install(host, base, root) == 0
    old = root / OLD_AGENT
    old.write_bytes(b"old agent\n")
    record = root / setup_host.RECORD
    data = json.loads(record.read_text(encoding="utf-8"))
    data["files"][OLD_AGENT] = ["old agent\n"]
    record.write_text(json.dumps(data), encoding="utf-8")
    if edited:
        old.write_bytes(b"mine now\n")
    capsys.readouterr()
    assert setup_host.install(host, base, root) == 0  # the update itself worked
    said = capsys.readouterr().out
    assert str(old) in said
    assert old.is_file() is edited
    assert (OLD_AGENT in json.loads(record.read_text(encoding="utf-8"))["files"]) is edited
    assert setup_host.remove(host, base, root) == (1 if edited else 0)
    assert old.is_file() is edited
    assert record.is_file() is edited
    if edited:
        assert old.read_bytes() == b"mine now\n"


def test_no_prompt_template_of_one_is_packaged():
    """git ls-files: what ships, whatever lies in the working folder."""
    ls = subprocess.run(
        ["git", "ls-files", "plugins"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert not [name for name in ls if "reader" in name.rsplit("/", 1)[-1]]
