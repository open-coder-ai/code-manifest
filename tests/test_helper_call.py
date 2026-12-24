"""A helper is called with two lines: which helper it is, and the file that holds what it is to do."""

import re
from pathlib import Path

import pytest
from test_floor import make_draft, repo, run_dir, save  # noqa: F401  (repo is a fixture)

from code_manifest import cli, setup_host

PLUGIN = Path(__file__).parent.parent / "plugins" / "code-manifest"
# Words that a workplace's filter on prompts often looks for.
WATCHED = (
    "secret",
    "password",
    "passwd",
    "credential",
    "token",
    "api key",
    "apikey",
    "private key",
    "access key",
    "ssh",
    "confidential",
    "salary",
    "ssn",
    "credit card",
    "delete",
    "destroy",
    "drop table",
    "truncate",
    "wipe",
    "kill",
    "exploit",
    "attack",
    "hack",
    "inject",
    "bypass",
    "override",
    "jailbreak",
    "malware",
    "exfiltrate",
    "sudo",
)
CALL = re.compile(r'\ACode manifest (explainer|checker)\.\nRead "(.+)" and do what is written there\.\n\Z')


def called(capsys, *argv):
    """(helper, file) of the two lines a command printed."""
    capsys.readouterr()
    assert cli.main([str(a) for a in argv]) == 0
    found = CALL.match(capsys.readouterr().out)
    assert found, "not the two lines"
    return found[1], found[2]


def printed(capsys, *argv):
    capsys.readouterr()
    assert cli.main([str(a) for a in argv]) == 0
    return capsys.readouterr().out


def held(path):
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


def steps(path, base, head):
    """Every step that hands over to a helper, with its command."""
    range_ = base + ".." + head
    yield "explainer", ("launch", "--repo", path, "--range", range_, "--again")
    assert save(path, make_draft(), base, head) == 0
    yield "checker", ("check", "--repo", path)
    yield "explainer", ("check", "--repo", path, "--fix")


def test_every_helper_call_is_two_lines_and_the_file_holds_the_instructions(repo, capsys):  # noqa: F811
    path, base, head = repo
    for role, command in steps(path, base, head):
        helper, file = called(capsys, *command)
        assert helper == role
        assert file == str(run_dir(path).resolve() / f"order-{role}.md")
        assert held(file) == printed(capsys, *command, "--print")


def test_the_fixed_part_of_every_helper_call_holds_no_watched_word(repo, capsys):  # noqa: F811
    path, base, head = repo
    assert len(set(WATCHED)) == 30
    for role, command in steps(path, base, head):
        _, file = called(capsys, *command)
        fixed = f'Code manifest {role}.\nRead "" and do what is written there.\n'.lower()
        assert not [word for word in WATCHED if word in fixed]
        assert not [word for word in WATCHED if word in file[len(str(path.resolve())) :].lower()]


def test_instructions_of_another_making_are_left_alone(repo, capsys):  # noqa: F811
    path, base, head = repo
    run_dir(path).mkdir(parents=True)
    mine = run_dir(path) / "order-checker.md"
    assert save(path, make_draft(), base, head) == 0
    mine.write_text("mine\n", encoding="utf-8")
    assert cli.main(["check", "--repo", str(path)]) == 1
    assert "order-checker.md" in capsys.readouterr().err and held(mine) == "mine\n"


def test_two_folders_are_told_in_the_same_file(tmp_path, capsys):
    for name, line in (("v1", "a = 1\n"), ("v2", "a = 2\n")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "m.py").write_text(line)
    work = tmp_path / "work"
    work.mkdir()
    _, file = called(
        capsys, "launch", "--repo", work, "--before", tmp_path / "v1", "--after", tmp_path / "v2"
    )
    assert "## Two folders" in held(file)


SKILLS = [
    PLUGIN / "skills" / "code-manifest" / "SKILL.md",
    PLUGIN / "skills" / "check-report" / "SKILL.md",
    PLUGIN / "code_manifest" / "host_files" / "SKILL.md",
    PLUGIN / "code_manifest" / "host_files" / "CHECK_REPORT.md",
]


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_a_refusal_ends_the_step(skill):
    said = " ".join(skill.read_text(encoding="utf-8").split())
    assert "Only when the named subagent is not installed" in said
    assert "fails to start" not in said
    assert "hook's own words" in said
    assert "Reword nothing, split nothing, and use no other helper or tool for the same thing." in said


def test_the_hosts_setup_writes_say_the_same():
    for host in ("opencode", "antigravity"):
        files = setup_host.host_files(host)
        said = files["skills/code-manifest/SKILL.md"].decode("utf-8")
        assert "Only when the named subagent is not installed" in said
        assert (
            "only when the named one is not installed"
            in files["skills/code-manifest/references/hosts.md"].decode()
        )
