"""A helper is called with two lines: which helper it is, and the file that holds what it is to do."""

import io
import json
import os
import re
import subprocess
import types
from pathlib import Path

import pytest
from test_floor import make_draft, repo, run_dir, save  # noqa: F401  (repo is a fixture)

from code_manifest import cli, setup_host
from code_manifest.revs import quoted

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
# Each stands in one place of a change and nowhere else.
MARKS = {
    "file": "account_number",
    "function": "zorvex_balance",
    "branch": "account-number-check",
    "subject": "plimsoll-ledger",
    "author": "Quillon Marrowby",
    "code": "vantablue_limit",
    "folder": "harrowgate_vault",
    "report": "kestrel_wording",
    "note": "ossuary_remark",
}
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


def under(path):
    """Where a command run in the repository says the instructions are."""
    return os.path.join(".code-manifest", "run", path)


def steps(path, base, head):
    """Every step that hands over to a helper, with its command."""
    range_ = base + ".." + head
    yield "explainer", ("launch", "--repo", path, "--range", range_, "--again")
    assert save(path, make_draft(), base, head) == 0
    yield "checker", ("check", "--repo", path)
    (run_dir(path) / "check-notes.json").write_text('{"verdict": "pass"}', encoding="utf-8")
    yield "explainer", ("check", "--repo", path, "--fix")


def test_every_helper_call_is_two_lines_and_the_file_holds_the_instructions(repo, capsys, monkeypatch):  # noqa: F811
    path, base, head = repo
    monkeypatch.chdir(path)
    for role, command in steps(path, base, head):
        helper, file = called(capsys, *command)
        assert helper == role
        assert file == under(f"order-{role}.md")
        assert "`Saved.`" in held(file) or "what the command printed" in held(file)
        word = r"EOF_[0-9a-f]{16}"  # made anew for each check
        assert re.sub(word, "", held(file)) == re.sub(word, "", printed(capsys, *command, "--print"))


def test_the_fixed_part_of_every_helper_call_holds_no_watched_word(repo, capsys):  # noqa: F811
    path, base, head = repo
    assert len(set(WATCHED)) == 30
    for role, command in steps(path, base, head):
        called(capsys, *command)
        fixed = f'Code manifest {role}.\nRead "" and do what is written there.\n'.lower()
        assert not [word for word in WATCHED if word in fixed]
        assert not [word for word in WATCHED if word in under("order-.md")]


def test_instructions_of_another_making_are_left_alone(repo, capsys):  # noqa: F811
    path, base, head = repo
    run_dir(path).mkdir(parents=True)
    mine = run_dir(path) / "order-checker.md"
    assert save(path, make_draft(), base, head) == 0
    mine.write_bytes(b"mine\n")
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


def bare(text):
    """A text with any case and any joining of words taken away."""
    return re.sub(r"[-_ ]", "", text).lower()


def marked_change(tmp_path):
    """A change with a mark of its own in every place a change has words; (repository, base, branch)."""
    path = tmp_path / MARKS["folder"]
    path.mkdir()

    def run(*args):
        who = f"user.name={MARKS['author']}"
        command = ["git", "-C", str(path), "-c", who, "-c", "user.email=q@example.com", *args]
        return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()

    run("init", "-q")
    source = path / f"{MARKS['file']}.py"
    source.write_text(f"def {MARKS['function']}(x):\n    if x.ok:\n        return 1\n")
    run("add", "-A")
    run("commit", "-qm", "start")
    base = run("rev-parse", "HEAD")
    run("checkout", "-qb", MARKS["branch"])
    source.write_text(f"def {MARKS['function']}(x):\n    if x.{MARKS['code']}:\n        return 2\n")
    run("commit", "-qam", MARKS["subject"])
    return path, base, MARKS["branch"]


def test_nothing_of_the_change_is_in_a_call_or_in_what_the_program_answers(tmp_path, capsys, monkeypatch):
    path, base, branch = marked_change(tmp_path)
    monkeypatch.chdir(path)
    range_ = base + ".." + branch
    crossed = []

    def call(*argv):
        capsys.readouterr()
        assert cli.main([str(a) for a in argv]) == 0
        crossed.append(capsys.readouterr().out)

    call("launch", "--repo", path, "--range", range_)
    draft = make_draft()
    draft["summary"] = f"The {MARKS['report']} of an earlier report."
    assert save(path, draft, base, branch) == 0
    call("check", "--repo", path)
    note = {"field": "summary", "problem": " ".join(MARKS.values()), "where": MARKS["file"] + ".py:2"}
    verdict = json.dumps({"verdict": "revise", "notes": [note]}).encode()
    monkeypatch.setattr("sys.stdin", types.SimpleNamespace(buffer=io.BytesIO(verdict)))
    call("check", "--repo", path, "--notes")
    call("check", "--repo", path, "--result")
    call("check", "--repo", path, "--fix")
    assert crossed[2:4] == ["Saved.\n", "Notes: 1.\n"]
    assert MARKS["code"] in held(under("order-explainer.md"))  # the notes are in the file, not in the call
    call("launch", "--repo", path, "--range", range_, "--again")  # after an earlier report
    said = bare("".join(crossed))
    assert not [name for name, mark in MARKS.items() if bare(mark) in said]


def test_from_outside_the_repository_the_call_holds_its_full_path(tmp_path, capsys, monkeypatch):
    path, base, branch = marked_change(tmp_path)
    monkeypatch.chdir(tmp_path)
    _, file = called(capsys, "launch", "--repo", path, "--range", base + ".." + branch)
    assert file == str(path.resolve() / ".code-manifest" / "run" / "order-explainer.md")


@pytest.mark.parametrize(
    ("given", "taken"),
    [
        (b'{"verdict": "pass"}', True),
        (b'{"verdict": "revise", "notes": [{"problem": "p"}]}', True),
        (b'{"verdict": "revise", "notes": []}', False),
        (b"looks fine", False),
    ],
)
def test_only_a_verdict_in_the_form_asked_for_is_kept(repo, capsys, monkeypatch, given, taken):  # noqa: F811
    path, base, head = repo
    assert save(path, make_draft(), base, head) == 0
    assert cli.main(["check", "--repo", str(path)]) == 0
    assert cli.main(["check", "--repo", str(path), "--result"]) == 1  # none yet
    monkeypatch.setattr("sys.stdin", types.SimpleNamespace(buffer=io.BytesIO(given)))
    assert (cli.main(["check", "--repo", str(path), "--notes"]) == 0) is taken
    assert (cli.main(["check", "--repo", str(path), "--result"]) == 0) is taken
    assert cli.main(["check", "--repo", str(path)]) == 0  # a new check starts without the old verdict
    assert not (run_dir(path) / "check-notes.json").exists()


def test_a_verdict_handed_on_by_the_lead_ends_as_one_the_checker_left(repo, capsys, monkeypatch):  # noqa: F811
    path, base, head = repo
    assert save(path, make_draft(), base, head) == 0
    reply = json.dumps({"verdict": "revise", "notes": [{"field": "summary", "problem": "p"}]}).encode()
    ends = []
    for given in (reply, reply + b"\n"):  # the checker's own input, and its reply as the lead passes it on
        _, file = called(capsys, "check", "--repo", path)
        assert (
            "you may only read or your shell has no such form, reply with the JSON itself and nothing else"
            in held(file)
        )
        monkeypatch.setattr("sys.stdin", types.SimpleNamespace(buffer=io.BytesIO(given)))
        printed(capsys, "check", "--repo", path, "--notes")
        ends.append(printed(capsys, "check", "--repo", path, "--result"))
    assert ends == ["Notes: 1.\n", "Notes: 1.\n"]


@pytest.mark.parametrize("skill", SKILLS[1::2], ids=lambda p: f"{p.parent.name}/{p.name}")
def test_the_lead_hands_on_a_read_only_checkers_verdict(skill):
    said = " ".join(skill.read_text(encoding="utf-8").split())
    step = said.split("Start exactly one fresh checker")[1].split(" 4. Run ")[0]
    assert (
        "write it unchanged, with your file-writing tool, to `REPO/.code-manifest/run/check-reply.json`"
        in step
    )
    assert "`code-manifest check --repo REPO --notes --from REPO/.code-manifest/run/check-reply.json`" in step
    assert "Never put the reply into a shell command." in step


def test_each_check_has_an_end_word_of_its_own_and_no_instruction_a_fixed_one(repo, capsys):  # noqa: F811
    path, base, head = repo
    assert save(path, make_draft(), base, head) == 0
    words = []
    for _ in range(2):
        said = printed(capsys, "check", "--repo", path, "--print")
        found = re.findall(r"<<'(\S+)'\n<your JSON>\n(\S+)\n", said)
        assert len(found) == 1 and found[0][0] == found[0][1]
        assert re.fullmatch(r"EOF_[0-9a-f]{16}", found[0][0])
        assert "A line break inside a value is written \\n" in said
        words.append(found[0][0])
    assert words[0] != words[1]
    texts = [p for p in PLUGIN.rglob("*") if p.suffix in (".md", ".txt")]
    assert not [
        p.name for p in texts if re.search(r"<<-?\s*['\"]?(?:EOF|END)\b", p.read_text(encoding="utf-8"))
    ]


@pytest.mark.skipif(os.name == "nt", reason="the command is written for a POSIX shell")
def test_a_planted_end_word_does_not_end_the_text(repo, capsys, tmp_path):  # noqa: F811
    path, base, head = repo
    assert save(path, make_draft(), base, head) == 0
    said = printed(capsys, "check", "--repo", path, "--print")
    command = said.split("```\n")[1]
    mark = tmp_path / "ran"
    # A weak model pastes a real line break, then lines a file planted: a usual end word and a command.
    text = f'{{"verdict": "revise", "notes": [{{"problem": "a\nEOF\nEND\ntouch {mark}\n"}}]}}'
    filled = command.replace("<your JSON>", text)
    shell = "cat >/dev/null " + filled[filled.index("<<") :]  # the same text, given to nothing that keeps it
    subprocess.run(["sh", "-c", shell], check=True)
    assert not mark.exists()


@pytest.mark.parametrize("name", ["check-reply.json", "../outside.json", "reply.txt"])
def test_a_reply_is_read_only_from_the_run_folder(repo, capsys, name):  # noqa: F811
    path, base, head = repo
    assert save(path, make_draft(), base, head) == 0
    assert cli.main(["check", "--repo", str(path)]) == 0
    file = run_dir(path) / name
    file.write_text('{"verdict": "pass"}\n', encoding="utf-8")
    taken = cli.main(["check", "--repo", str(path), "--notes", "--from", str(file)]) == 0
    assert taken is (name == "check-reply.json")
    assert (cli.main(["check", "--repo", str(path), "--result"]) == 0) is taken


ODD_FOLDERS = ["a$(touch ran)b", "a`touch ran`b", "it's $(touch ran)", "with space", "it's here", "plain"]


def commands(said):
    """Every command the program wrote into these instructions, with its arguments read as a shell reads them."""
    lines = re.findall(r"code-manifest (?:diff|check --repo) [^\n]*?(?=`; run| <<')", said)
    assert len(lines) == 2
    for line in lines:
        yield line.replace("code-manifest", "printf '%s\\0'", 1)


@pytest.mark.skipif(os.name == "nt", reason="read by a POSIX shell; Git Bash reads these quotes the same way")
@pytest.mark.parametrize("folder", ODD_FOLDERS)
def test_a_folder_name_is_only_a_name_in_every_command(tmp_path, capsys, folder):
    path = tmp_path / folder
    path.mkdir()

    def run(*args):
        command = ["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.com", *args]
        return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()

    run("init", "-q")
    shas = []
    for line in ("a = 1\n", "a = 2\n"):
        (path / "m.py").write_text(line)
        run("add", "-A")
        run("commit", "-qm", "c")
        shas.append(run("rev-parse", "HEAD"))
    assert save(path, make_draft(), *shas) == 0
    said = printed(capsys, "check", "--repo", path, "--print")
    where = str(path.resolve())
    for command in commands(said):
        read = subprocess.run(["sh", "-c", command], check=True, capture_output=True, cwd=tmp_path)
        assert where.encode() in read.stdout.split(b"\0")
    explainer = printed(capsys, "launch", "--repo", path, "--range", "..".join(shas), "--again", "--print")
    if folder in ("plain", "with space", "it's here"):  # held by double quotes: the order is as before
        assert "In every command write the repository" not in explainer
        assert f'--repo "{where}"' in said
    else:
        written = re.search(r"starting: (.+)", explainer)[1]
        read = subprocess.run(
            ["sh", "-c", f"printf %s {written}/x"], check=True, capture_output=True, cwd=tmp_path
        )
        assert read.stdout.decode() == str(path) + "/x"
    assert not list(tmp_path.rglob("ran"))


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_the_skills_say_to_quote_the_path(skill):
    assert "In every command, put `REPO`, and any path under it, in single quotes" in skill.read_text(
        encoding="utf-8"
    )


def test_a_windows_path_stays_as_it_was():
    assert quoted(r"C:\Users\a b\repo") == '"C:\\Users\\a b\\repo"'
