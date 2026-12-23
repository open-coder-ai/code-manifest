"""`setup opencode|antigravity`: write the skill and the agent into that agent's folder, or remove them.

It writes into a person's home folder, so it touches only the names listed by host_files(), keeps the text it
wrote in a record file beside them, never overwrites a file it did not write and never goes through a link
below the folder it sets up. In the person's own folders a link at or above that folder is followed
(dotfiles); with --project no link is.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from . import __version__
from .gitexe import GitMissing
from .ids import git_command
from .links import is_link
from .render import plain_words_text

PACKAGE = Path(__file__).parent
DESCRIPTION = "Explains what a change does, in plain English, per changed function or region, with citations."
RECORD = "code-manifest-setup.json"
SKILL = "skills/code-manifest/SKILL.md"
# These hosts put every skill in one list, so the check's skill carries the tool's name.
CHECK_NAME = "code-manifest-check-report"
CHECK_SKILL = f"skills/{CHECK_NAME}/SKILL.md"
ROLES = {
    "explainer": "Reads a diff range with a fresh context and writes the plain-English explanation of what the "
    "change does. Started only by the code-manifest skill with a repository and a range.",
    "checker": "Compares a saved Code manifest report with the code. Started only by the "
    "code-manifest-check-report skill, when a person asks for the report to be checked.",
}
# The files each skill opens before a step: host_files/<skill>.<name> goes to that skill's references/.
REFERENCES = {
    "code-manifest": ("hosts.md", "limits.md", "two-folders.md", "two-versions.md"),
    "check-report": ("hosts.md", "two-versions.md"),
}
# OpenCode 1 and 2 both read the `permission` map; the last matching rule wins, so "*" comes first.
OPENCODE_RULES = {
    "explainer": "permission:\n  task: deny\n  skill: deny\n",
    "checker": "permission:\n  edit: deny\n  task: deny\n  skill: deny\n",
}
# Only names Antigravity's docs list: an unknown one may hang the subagent.
ANTIGRAVITY_TOOLS = {
    "explainer": ("read_file", "write_file", "run_command", "send_message"),
    "checker": ("read_file", "run_command", "send_message"),
}
# Files an earlier version wrote and this one no longer does; setup takes its own away.
RETIRED = ("agents/code-manifest-reader.md",)
# Files a desktop may drop into any folder; they are not a reason to stop.
NOISE = {".DS_Store", "Thumbs.db", "desktop.ini"}


class SetupError(Exception):
    """A reason setup stops before it changes anything."""


def _agent(host: str, role: str) -> str:
    """One agent file: the host's header over the same instructions every other host gets."""
    head = f"description: {json.dumps(ROLES[role])}\n"
    if host == "opencode":
        head += "mode: subagent\n" + OPENCODE_RULES[role]
    else:
        tools = "".join(f"  - {tool}\n" for tool in ANTIGRAVITY_TOOLS[role])
        head = f"name: code-manifest-{role}\n{head}tools:\n{tools}mainAgent: false\nsubagent: true\n"
    # The checker's instructions are its whole prompt, printed by `check`; its file only says how to behave.
    source = "templates/checker_agent.txt" if role == "checker" else f"prompt_templates/{role}.md"
    body = (PACKAGE / source).read_text(encoding="utf-8")
    return f"---\n{head}---\n\n" + body.replace("__PLAIN_WORDS__", plain_words_text())


def host_files(host: str) -> dict[str, bytes]:
    """Every file setup writes for a host, by path under its root."""
    texts = {SKILL: (PACKAGE / "host_files" / "SKILL.md").read_text(encoding="utf-8")}
    check_skill = (PACKAGE / "host_files" / "CHECK_REPORT.md").read_text(encoding="utf-8")
    texts[CHECK_SKILL] = check_skill.replace("\nname: check-report\n", f"\nname: {CHECK_NAME}\n", 1)
    for skill, names in REFERENCES.items():
        folder = Path(SKILL if skill == "code-manifest" else CHECK_SKILL).parent.as_posix()
        for name in names:
            source = PACKAGE / "host_files" / f"{skill}.{name}"
            texts[f"{folder}/references/{name}"] = source.read_text(encoding="utf-8")
    for role in ROLES:
        texts[f"agents/code-manifest-{role}.md"] = _agent(host, role)
    if host == "antigravity":
        manifest = {
            "$schema": "https://antigravity.google/schemas/v1/plugin.json",
            "name": "code-manifest",
            "version": __version__,
            "description": DESCRIPTION,
            "repository": "https://github.com/open-coder-ai/code-manifest",
            "license": "Apache-2.0",
        }
        texts["plugin.json"] = json.dumps(manifest, indent=2) + "\n"
    return {name: text.encode("utf-8") for name, text in texts.items()}


def _project_root() -> Path:
    """The git top level of the current folder, or the current folder outside git."""
    cmd, env = git_command(os.getcwd(), "rev-parse", "--show-toplevel")
    done = subprocess.run(cmd, capture_output=True, env=env, check=False)
    top = done.stdout.decode("utf-8", errors="replace").strip() if done.returncode == 0 else ""
    return Path(top or Path.cwd())


def locate(host: str, project: bool) -> tuple[Path, Path]:
    """(base, root): the folder the person already has, and the folder under it that setup writes."""
    if project:
        base = _project_root()
        parts = (".opencode",) if host == "opencode" else (".agents", "plugins", "code-manifest")
    elif host == "antigravity":
        base, parts = Path.home(), (".gemini", "config", "plugins", "code-manifest")
    elif custom := os.environ.get("OPENCODE_CONFIG_DIR"):
        base, parts = Path(custom), ()
    elif xdg := os.environ.get("XDG_CONFIG_HOME"):
        base, parts = Path(xdg), ("opencode",)
    else:
        # OpenCode uses this folder on Windows too: it takes the home folder and adds .config.
        base, parts = Path.home(), (".config", "opencode")
    base = Path(os.path.abspath(base))
    return base, base.joinpath(*parts)


def follow(base: Path, root: Path) -> tuple[Path, Path]:
    """(base, root) with the links at or above the root followed, as many folders apart as before."""
    levels = len(root.relative_to(base).parts)
    real = Path(os.path.realpath(root))
    above = [real, *real.parents]
    return above[min(levels, len(above) - 1)], real


def _check_path(base: Path, path: Path, *, folder: bool = False) -> None:
    """Stop when a step from base down to path is a link, or is not the kind of thing it has to be."""
    step = base
    parts = path.relative_to(base).parts
    for i, part in enumerate(parts):
        step = step / part
        if is_link(step):
            raise SetupError(
                f"{step} is a link; setup does not write or remove through it. "
                "Put a real file or folder there, or remove the link, then run this again."
            )
        if not os.path.lexists(step):
            return
        wanted_folder = folder or i < len(parts) - 1
        if not (step.is_dir() if wanted_folder else step.is_file()):
            raise SetupError(f"{step} is in the way: it is not a {'folder' if wanted_folder else 'file'}.")


def _level(folder: Path, root: Path) -> str:
    """A folder as the record names it: from the root, so the name holds wherever a link leads."""
    return Path(os.path.relpath(folder, root)).as_posix()


def _known_folders(files: dict[str, bytes], base: Path, root: Path) -> list[Path]:
    """Every folder setup may have made, deepest first: those of its files, and those down to the root."""
    found = {root}
    for name in files:
        found.update(root / parent for parent in Path(name).parents)
    found.update(p for p in root.parents if base in p.parents)
    return sorted((p for p in found if p != base), key=lambda p: len(p.parts), reverse=True)


def _read_record(root: Path, files: dict[str, bytes]) -> tuple[dict[str, list[str]], list[str]]:
    """The texts setup wrote, for names it knows only, and the folders it made."""
    path = root / RECORD
    if not path.exists():
        return {}, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        wrote = {n: [str(text) for text in v] for n, v in data["files"].items() if n in files or n in RETIRED}
        return wrote, [str(f) for f in data["folders"]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise SetupError(f"{path} cannot be read as the record of an earlier setup: {exc}") from exc


def _write(path: Path, data: bytes) -> None:
    """Replace path with data in one step."""
    fd, temp = tempfile.mkstemp(prefix=".cm-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(temp, 0o644)
        os.replace(temp, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)


def _as_written(path: Path, texts: list[str]) -> bool:
    """True when the file still holds, byte for byte, a text setup wrote there."""
    return path.read_bytes() in [text.encode("utf-8") for text in texts]


def _write_record(root: Path, wrote: dict[str, list[str]], folders: list[str]) -> None:
    record = {"files": wrote, "folders": folders, "place": str(root)}
    text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    _write(root / RECORD, text.encode("utf-8"))


def _check_all(base: Path, root: Path, files: dict[str, bytes]) -> None:
    _check_path(base, root, folder=True)
    for name in (*files, *RETIRED, RECORD):
        _check_path(base, root / name)


def _foreign(root: Path, host: str, files: dict[str, bytes], wrote: dict[str, list[str]]) -> list[Path]:
    """Files that are not setup's: at one of its names, or anywhere in the Antigravity plugin folder.

    Antigravity loads every agent in a plugin folder, so another file there would be loaded beside ours.
    """
    found = [root / name for name in files if os.path.lexists(root / name) and name not in wrote]
    if host == "antigravity" and root.is_dir():
        for folder, folders, names in os.walk(root):
            links = [n for n in folders if is_link(Path(folder) / n)]
            for path in (Path(folder) / n for n in (*names, *links)):
                name = path.relative_to(root).as_posix()
                if name not in files and name not in wrote and name != RECORD and path.name not in NOISE:
                    found.append(path)
    return sorted(set(found))


def _retire(root: Path, wrote: dict[str, list[str]]) -> None:
    """Take away the retired files still as setup wrote them; a changed one stays and is named."""
    for name in RETIRED:
        path = root / name
        if name not in wrote:
            continue
        if path.is_file() and not _as_written(path, wrote[name]):
            print(f"no longer used, left alone, you changed it: {path}")
            continue
        if path.is_file():
            path.unlink()
            print(f"removed, no longer used: {path}")
        del wrote[name]


def install(host: str, base: Path, root: Path) -> int:
    """Write or update the host's files; 1 when a file the person changed was left alone."""
    files = host_files(host)
    _check_all(base, root, files)
    wrote, folders = _read_record(root, files)
    if foreign := _foreign(root, host, files, wrote):
        listed = "".join(f"\n  {path}" for path in foreign)
        raise SetupError(f"setup did not write these files and changes nothing:{listed}\nMove them first.")
    _retire(root, wrote)
    changed = [
        n for n in wrote if n in files and (root / n).is_file() and not _as_written(root / n, wrote[n])
    ]
    made = [f for f in reversed(_known_folders(files, base, root)) if not f.exists()]
    folders = sorted({*folders, *(_level(f, root) for f in made)})
    for folder in made:
        folder.mkdir(exist_ok=True)
    # The record names the new content before it is written, so a run that stops half way can be run again.
    wanted = {name: data.decode("utf-8") for name, data in files.items() if name not in changed}
    both = {n: sorted({*wrote.get(n, []), text}) for n, text in wanted.items()}
    _write_record(root, {**wrote, **both}, folders)
    for name, data in files.items():
        path = root / name
        if name in changed:
            print(f"left alone, you changed it: {path}")
        elif path.is_file() and path.read_bytes() == data:
            print(f"unchanged: {path}")
        else:
            _check_path(base, path)
            _write(path, data)
            print(f"wrote: {path}")
    _write_record(root, {**wrote, **{n: [text] for n, text in wanted.items()}}, folders)
    print(f"record of these files: {root / RECORD}")
    if changed:
        print("Move the changed files away and run this again to get the current ones.", file=sys.stderr)
    return 1 if changed else 0


def remove(host: str, base: Path, root: Path) -> int:
    """Take away what setup wrote; 1 when a file the person changed stays."""
    files = host_files(host)
    _check_all(base, root, files)
    wrote, folders = _read_record(root, files)
    if not (root / RECORD).exists():
        print(f"nothing to remove: no record of a setup in {root}")
        return 0
    kept = {}
    for name in sorted(wrote):
        path = root / name
        if not path.exists():
            continue
        if _as_written(path, wrote[name]):
            path.unlink()
            print(f"removed: {path}")
        else:
            kept[name] = wrote[name]
            print(f"left alone, you changed it: {path}")
    if kept:
        _write_record(root, kept, folders)
    else:
        (root / RECORD).unlink()
        print(f"removed: {root / RECORD}")
    for folder in _known_folders(files, base, root):
        if _level(folder, root) in folders and folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
            print(f"removed empty folder: {folder}")
    return 1 if kept else 0


def add_parser(sub) -> None:
    """The `setup` command of the command line."""
    p = sub.add_parser("setup", help="set up code-manifest in OpenCode or Google Antigravity")
    p.add_argument("host", choices=("opencode", "antigravity"))
    p.add_argument("--project", action="store_true", help="write to this project's folders, not your own")
    p.add_argument("--remove", action="store_true", help="take away only what setup wrote")


def run(args: argparse.Namespace) -> int:
    """Run `setup`; 1 when it stopped or left a changed file."""
    try:
        base, root = locate(args.host, args.project)
        if not args.project:
            asked, (base, root) = root, follow(base, root)
            if root != asked:
                print(f"{asked} leads through a link to {root}")
        if not args.remove:
            base.mkdir(parents=True, exist_ok=True)
        return (remove if args.remove else install)(args.host, base, root)
    except (SetupError, GitMissing, OSError) as exc:
        print(f"code-manifest setup: {exc}", file=sys.stderr)
        return 1
