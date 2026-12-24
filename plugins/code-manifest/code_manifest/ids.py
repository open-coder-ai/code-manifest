"""Source reading and rule ids for the report."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from functools import lru_cache

from .gitexe import git_exe
from .names import argument, decode, real, unchanged
from .revs import inside
from .revs import plain as plain_revision


def flat(text: str) -> str:
    """Text with runs of white space collapsed to one space."""
    return re.sub(r"\s+", " ", text).strip()


STORE_WORK = "empty"
# Git reaches no other place for a floor command, whatever the project's settings say: a partial clone
# would otherwise fetch a missing file by starting what those settings name.
NO_FETCH = {"GIT_ALLOW_PROTOCOL": "none", "GIT_NO_LAZY_FETCH": "1"}


class Store(str):
    """The git folder of a two-folder comparison: read with no setting of the person or of the folders."""


# What a repository's own settings may not do on a call of this program: start a program they name.
# Said on the command line, these win over every settings file, an included one too.
_SAFE_SETTINGS = (
    "core.hooksPath=" + os.devnull,
    "core.fsmonitor=false",
    "core.sshCommand=",
    "core.askPass=",
    "credential.helper=",
    "log.showSignature=false",
    "diff.submodule=short",
)
# The commands that would start a diff program or text converter named in settings, unless told not to.
_NO_CONVERTERS = ("--no-ext-diff", "--no-textconv")
_CONVERTS = {
    "diff": _NO_CONVERTERS,
    "show": _NO_CONVERTERS,
    "log": _NO_CONVERTERS,
    "grep": _NO_CONVERTERS[1:],
}
# Also keeps a name Windows or macOS treats as special (git~1, aux) in a store that is never checked out.
_STORE_SETTINGS = (
    *_SAFE_SETTINGS,
    "core.longpaths=true",
    "core.protectNTFS=false",
    "core.protectHFS=false",
    "core.precomposeunicode=false",
)


def _store_env(store: str) -> dict[str, str]:
    """This process's environment without any git variable, system or personal setting.

    Git may fetch nothing for a store and takes no other folder's settings for it, whatever its files say.
    """
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_") or k == "GIT_EXEC_PATH"}
    home = os.path.join(store, STORE_WORK)  # empty, so an older git finds no personal setting there
    env.update(HOME=home, XDG_CONFIG_HOME=home, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    env.update(GIT_ATTR_NOSYSTEM="1", GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0")
    env.update(NO_FETCH, GIT_COMMON_DIR=store)
    env.update(GIT_DEFAULT_HASH="sha1", GIT_DEFAULT_REF_FORMAT="files")
    return env


def _unconverted(args: tuple[str, ...]) -> list[str]:
    """The arguments with the no-converter options put right after the command's name."""
    at = 0
    while at < len(args) and args[at].startswith("-"):
        at += 2 if args[at] == "-c" else 1
    extra = _CONVERTS.get(args[at], ()) if at < len(args) else ()
    return [*args[: at + 1], *extra, *args[at + 1 :]]


def _options(pairs: tuple[str, ...]) -> list[str]:
    """The options every call starts with."""
    return ["--no-pager", *(part for setting in pairs for part in ("-c", setting))]


def git_command(repo: str, *args: str) -> tuple[list[str], dict[str, str]]:
    """The command and environment that run git on a repository, or on a folder comparison's store.

    A store is named outright, so a broken one never makes git look for a repository around it. Its work
    folder stays empty: git reads .gitattributes from the index only when a repository has a work folder.
    """
    args = tuple(_unconverted(args))
    if not isinstance(repo, Store):
        env = {**os.environ, **NO_FETCH, "GIT_PAGER": "cat", "GIT_TERMINAL_PROMPT": "0"}
        return [git_exe(repo), "-C", repo, *_options(_SAFE_SETTINGS), *args], env
    settings = _options(_STORE_SETTINGS)
    work = os.path.join(repo, STORE_WORK)
    exe = git_exe(os.path.dirname(os.path.dirname(repo)))  # a store is REPO/.code-manifest/NAME
    return [exe, "-C", work, "--git-dir=" + repo, "--work-tree=.", *settings, *args], _store_env(repo)


def git(repo: str, *args: str) -> str | None:
    """Output of a git command in repo, decoded as UTF-8 whatever the locale; None when it fails."""
    cmd, env = git_command(repo, *args)
    done = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", env=env, check=False)
    return done.stdout if done.returncode == 0 else None


def git_names(repo: str, *args: str | bytes) -> str | None:
    """Output that lists file names (-z), each byte of a name kept; None when git fails."""
    cmd, env = git_command(repo, *args)
    done = subprocess.run(cmd, capture_output=True, env=env, check=False)
    return decode(done.stdout) if done.returncode == 0 else None


@lru_cache(maxsize=4)
def _blobs(repo: str, commit: str) -> dict[str, str]:
    """By decoded name, the id of every file a commit holds."""
    rows = (git_names(repo, "ls-tree", "-r", "-z", "--full-tree", commit) or "").split("\0")
    return {name: head.split()[2] for head, _, name in (row.partition("\t") for row in rows) if name}


def norm_file(file: str) -> str:
    """A file name as git spells it: forward slashes, no leading ./ and no doubled slashes."""
    return re.sub(r"/+", "/", file.replace("\\", "/")).removeprefix("./")


def read_source(repo: str, commit: str | None, file: str) -> str | None:
    """File text at a commit when one is given, else from the working tree; None if unreadable.

    `file` is a name as a report shows it. A name that git cannot take as an argument, or that holds a
    backslash, is looked up in the commit's list of files and read by its id.
    """
    spelled, file = file, norm_file(file)
    if commit:
        if not plain_revision(commit):
            return None
        if unchanged(file) and "\\" not in spelled and argument(file) is not None:
            return git(repo, "show", "--end-of-options", commit + ":" + file)
        held = _blobs(repo, resolve(repo, commit) or commit)
        oid = held.get(real(spelled)) or held.get(real(file))
        return git(repo, "cat-file", "blob", oid) if oid else None
    path = inside(repo, real(file))
    try:
        return path.read_text(encoding="utf-8", errors="replace") if path and path.is_file() else None
    except (OSError, ValueError):  # a name this system cannot open
        return None


def resolve(repo: str, rev: str | None) -> str | None:
    """The full commit id a revision names in repo; None when it names no commit."""
    ask = ("rev-parse", "--verify", "--quiet", "--end-of-options")
    out = git(repo, *ask, rev + "^{commit}") if rev and plain_revision(rev) else None
    return out.strip() if out else None


def assign_ids(report: dict) -> dict:
    """Give each rule an id from the file and function it cites first; a repeat gets a counter."""
    seen: dict[str, int] = {}
    for rule in report.get("rules") or []:
        cites = [
            i["citation"] for k in ("outcomes", "decisions") for i in rule.get(k) or [] if i.get("citation")
        ]
        where = (
            [cites[0]["file"], (cites[0].get("function") or "")] if cites else [rule.get("entry_point", "")]
        )
        base = hashlib.sha1("|".join(where).encode()).hexdigest()[:12]
        seen[base] = seen.get(base, 0) + 1
        rule["id"] = base if seen[base] == 1 else base + "-" + str(seen[base])
    return report
