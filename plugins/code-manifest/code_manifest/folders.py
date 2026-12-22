"""Two folders with no git project: each held as one commit of a bare store in REPO/.code-manifest."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .ids import STORE_WORK, Store, git, git_command, resolve
from .text import say

# What a range holds in this mode. No branch or tag name can hold ":", and neither shell reads it.
WORDS = ("folder:before", "folder:after")
RANGE = "..".join(WORDS)
_REFS = {WORDS[0]: "refs/heads/before", WORDS[1]: "refs/heads/after"}
SIDES = ("before", "after")
STORE = "folders.git"
MARK = "code-manifest-store.json"
_OWN = {"made_by": "code-manifest", "kind": "folder-store"}
# Version control's own folders, and this tool's; compared without case.
LEFT_FOLDERS = frozenset({".git", ".svn", ".hg", ".bzr", "cvs", "$tf", ".code-manifest"})
NAME_LIMIT = 60
BATCH = 500
PROGRESS_SECONDS = 5
LONG_PATH = 250  # from here a Windows path may be more than git opens by name
# The settings git itself writes into a new bare store, on Linux, macOS and Windows.
_INIT_KEYS = frozenset(
    {"repositoryformatversion", "filemode", "bare", "logallrefupdates", "symlinks", "ignorecase"}
    | {"precomposeunicode"}
)
_INIT_LINE = re.compile(r"\t(\w+) = (?:true|false|0)")
# Files that make git take settings or objects from elsewhere; this tool writes none of them.
_NEVER = ("commondir", "config.worktree", "objects/info/alternates", "info/attributes")
_NAME_SURROGATE = 0x20000000  # the reparse tags that stand for another path: links and junctions
_WHO = {"NAME": "code-manifest", "EMAIL": "code-manifest@invalid", "DATE": "2000-01-01T00:00:00Z"}
_IDENTITY = {f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER") for key, value in _WHO.items()}


class FolderError(RuntimeError):
    """A folder comparison cannot be made, read or removed; the message says why."""


@dataclass
class Side:
    """What one folder holds: files to compare, and what is left out, by name inside the folder."""

    root: str
    files: dict[str, str] = field(default_factory=dict)
    links: set[str] = field(default_factory=set)
    others: set[str] = field(default_factory=set)
    control: int = 0


def shown(text: str) -> str:
    """A file name safe to print and to store as JSON text, whatever bytes it holds."""
    return text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def clean_name(given: str | None, default: str) -> str:
    """A name to show for a side: one line, no control or direction characters, not over the limit."""
    text = "".join(" " if unicodedata.category(c)[0] in "CZ" else c for c in given or "")
    return " ".join(text.split())[:NAME_LIMIT].strip() or default


def store_path(repo: str) -> Path:
    """Where the store of a working folder is."""
    return Path(repo).resolve() / ".code-manifest" / STORE


def _is_link(path: str | os.PathLike) -> bool:
    """True for a symbolic link or a Windows junction, which is never followed."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_reparse_tag", 0) & _NAME_SURROGATE)


def _info(path: Path) -> dict | None:
    """The record of a store this tool made; None for anything else, a link included."""
    mark = path / MARK
    if _is_link(path) or not path.is_dir() or path.resolve() != path or _is_link(mark) or not mark.is_file():
        return None
    try:
        data = json.loads(mark.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) and all(data.get(k) == v for k, v in _OWN.items()) else None


def info(where: str) -> dict:
    """The record of the store a floor command reads."""
    data = _info(Path(where))
    if data is None:
        raise FolderError(say("folders_gone"))
    return data


def _as_made(path: Path) -> bool:
    """True when a store holds only what this tool puts in one. The record alone is no proof: it can be copied."""
    config, work = path / "config", path / STORE_WORK
    if any(os.path.lexists(path / name) for name in _NEVER) or _is_link(config) or _is_link(work):
        return False
    try:
        head, *rows = config.read_text(encoding="utf-8").splitlines()
        if os.listdir(work):
            return False
    except (OSError, ValueError):
        return False
    found = [_INIT_LINE.fullmatch(row) for row in rows]
    return head == "[core]" and all(m is not None and m[1] in _INIT_KEYS for m in found)


def _store(repo: str) -> Store:
    """The store of a working folder, for a command that did not just build it: refused unless as made."""
    path = store_path(repo)
    if _info(path) is None:
        raise FolderError(say("folders_gone"))
    if not _as_made(path):
        raise FolderError(say("folders_changed", path=path))
    return Store(str(path))


def locate(repo: str, range_: str) -> tuple[str, str, str] | None:
    """Where git reads from for REPO and RANGE, with the base and head to ask it for.

    The one answer for every command: the store only for the folder words, else the repository itself.
    None when the range is not BASE..HEAD.
    """
    base, sep, head = range_.partition("..")
    if range_ == RANGE:
        return _store(repo), _REFS[base], _REFS[head]
    return (repo, base, head or "HEAD") if sep and base else None


def locate_rev(repo: str, rev: str) -> tuple[str, str]:
    """Where git reads one revision from. A commit id reaches the store only when REPO is no repository."""
    if rev in _REFS:
        return _store(repo), _REFS[rev]
    if git(repo, "rev-parse", "--git-dir") is None and _info(store_path(repo)) is not None:
        return _store(repo), rev
    return repo, rev


# ---------------------------------------------------------------- reading the two folders


def _within(path: Path, root: Path) -> bool:
    """True when path is root or lies inside it, by identity, so the letter case of a name does not matter."""
    return any(p.exists() and os.path.samefile(p, root) for p in (path, *path.parents))


def checked_folders(repo: str, before: str, after: str) -> tuple[Path, Path]:
    """The two folders as resolved once, refused when they cannot be compared."""
    if not Path(repo).is_dir():
        raise FolderError(say("folders_missing", path=repo))
    real = []
    for given in (before, after):
        try:
            path = Path(given).resolve()
            ok = bool(given) and path.is_dir()
        except (OSError, RuntimeError, ValueError):
            ok = False
        if not ok:
            raise FolderError(say("folders_missing", path=given))
        if os.path.normcase(os.path.abspath(given)) != os.path.normcase(str(path)):
            print(say("folders_resolved", given=given, used=str(path)), file=sys.stderr)
        real.append(path)
    old, new = real
    if os.path.samefile(old, new):
        raise FolderError(say("folders_same"))
    if _within(old, new) or _within(new, old):
        raise FolderError(say("folders_nested"))
    work = Path(repo).resolve()
    for path in real:
        if _within(work, path):
            raise FolderError(say("folders_work_inside", folder=str(path)))
    return old, new


def _extended(path: str) -> str:
    """A Windows path that Python opens however long it is; any other path as it is."""
    if os.name != "nt" or path.startswith("\\\\?\\"):
        return path
    return "\\\\?\\UNC\\" + path[2:] if path.startswith("\\\\") else "\\\\?\\" + path


class Progress:
    """Says how far a long read is, once it has taken five seconds."""

    def __init__(self) -> None:
        self.last = time.monotonic()

    def tick(self, message: str, count: int) -> None:
        if time.monotonic() - self.last >= PROGRESS_SECONDS:
            self.last = time.monotonic()
            print(say(message, count=count), file=sys.stderr, flush=True)


def scan(root: Path, side: str, progress: Progress) -> Side:
    """Every regular file under root, never through a link; control folders are left out."""
    found = Side(str(root))
    pending = [""]
    while pending:
        folder = pending.pop()
        # Joined part by part: a long Windows path takes no forward slash.
        path = os.path.join(found.root, *folder.split("/")) if folder else found.root
        try:
            with os.scandir(_extended(path)) as entries:
                listed = list(entries)
        except OSError as exc:
            raise FolderError(say("folders_unreadable", path=shown(folder or "."), side=side)) from exc
        for entry in listed:
            name = folder + "/" + entry.name if folder else entry.name
            if _is_link(entry.path):
                found.links.add(name)
                continue
            is_dir = entry.is_dir(follow_symlinks=False)
            if entry.name.casefold() in LEFT_FOLDERS and (is_dir or entry.name.casefold() == ".git"):
                found.control += 1
            elif is_dir:
                pending.append(name)
            elif entry.is_file(follow_symlinks=False):
                found.files[name] = os.path.join(found.root, *name.split("/"))
            else:
                found.others.add(name)
        progress.tick("folders_listed", len(found.files))
    return found


def _drop_unmatched(old: Side, new: Side) -> None:
    """Leave out of both sides what one side holds as a link or a special file, so nothing looks removed."""
    left = old.links | old.others | new.links | new.others
    if not left:
        return
    for side in (old, new):
        for name in list(side.files):
            parts = name.split("/")
            if any("/".join(parts[: n + 1]) in left for n in range(len(parts))):
                del side.files[name]


def _read(path: str, name: str, side: str) -> bytes:
    try:
        with open(_extended(path), "rb") as handle:
            return handle.read()
    except OSError as exc:
        raise FolderError(say("folders_unreadable", path=shown(name), side=side)) from exc


# ---------------------------------------------------------------- writing the store


def _run(store: Store, args: tuple[str, ...], data: bytes | None = None, **extra: str) -> tuple[bytes, str]:
    """Run one plumbing command on the store; its output and what it said, refused when it fails."""
    cmd, env = git_command(store, *args)
    done = subprocess.run(cmd, input=data, capture_output=True, env={**env, **extra}, check=False)
    said = done.stderr.decode("utf-8", "replace")
    if done.returncode:
        raise FolderError(say("folders_git", command=args[0], reason=said.strip()))
    return done.stdout, said


def _by_name(path: str) -> bool:
    """True when git can take this path on a line of its standard input."""
    return "\n" not in path and "\r" not in path and (os.name != "nt" or len(path) < LONG_PATH)


def _hash(store: Store, side: Side, label: str, progress: Progress) -> dict[str, str]:
    """Write every file of a side as a blob, byte for byte; blob id by name."""
    write = ("hash-object", "-w", "--no-filters")
    ids: dict[str, str] = {}
    listed = [name for name, path in side.files.items() if _by_name(path)]
    for start in range(0, len(listed), BATCH):
        batch = listed[start : start + BATCH]
        paths = b"".join(os.fsencode(side.files[name]) + b"\n" for name in batch)
        try:
            out, _ = _run(store, (*write, "--stdin-paths"), paths)
        except FolderError:
            for name in batch:  # name the file, when that is the reason
                _read(side.files[name], name, label)
            raise
        ids.update(zip(batch, out.decode("ascii").split(), strict=True))
        progress.tick("folders_read", len(ids))
    for name, path in side.files.items():
        if name not in ids:  # a name with a line break, or too long for git to open: hand it the bytes
            out, _ = _run(store, (*write, "--stdin"), _read(path, name, label))
            ids[name] = out.decode("ascii").strip()
    return ids


def _commit(store: Store, label: str, blobs: dict[str, str], index: str | None) -> str:
    """One commit that holds these blobs under their names; its tree id."""
    extra = {"GIT_INDEX_FILE": index} if index else {}
    rows = b"".join(
        b"100644 " + oid.encode("ascii") + b"\t" + os.fsencode(name) + b"\0"
        for name, oid in sorted(blobs.items())
    )
    _, said = _run(store, ("update-index", "-z", "--add", "--index-info"), rows, **extra)
    if "Ignoring path" in said:
        raise FolderError(say("folders_git", command="update-index", reason=said.strip()))
    tree = _run(store, ("write-tree",), **extra)[0].decode("ascii").strip()
    commit = _run(store, ("commit-tree", tree, "-m", "code-manifest folder"), **_IDENTITY)[0]
    _run(store, ("update-ref", "refs/heads/" + label, commit.decode("ascii").strip()))
    return tree


def _only_line_endings(old: str, new: str, name: str) -> bool:
    """True when two different text files are the same once their line endings are made alike."""
    one, two = _read(old, name, SIDES[0]), _read(new, name, SIDES[1])
    if b"\0" in one or b"\0" in two:
        return False
    return one.replace(b"\r\n", b"\n").replace(b"\r", b"\n") == two.replace(b"\r\n", b"\n").replace(
        b"\r", b"\n"
    )


def _fill(store: Store, sides: list[Side]) -> tuple[list[str], bool]:
    """Write both sides into a new store; the files differing only in line endings, and any difference."""
    _, env = git_command(store)
    done = subprocess.run(
        ["git", "init", "-q", "--bare", "--template=", str(store)], capture_output=True, env=env, check=False
    )
    if done.returncode:
        raise FolderError(say("folders_git", command="init", reason=done.stderr.decode("utf-8", "replace")))
    os.mkdir(os.path.join(str(store), STORE_WORK))
    progress = Progress()
    old, new = sides
    blobs = [_hash(store, side, label, progress) for side, label in zip(sides, SIDES, strict=True)]
    # The after tree stays in the store's own index, which the diff compares with (changes.py).
    before = _commit(store, SIDES[0], blobs[0], os.path.join(str(store), "index.before"))
    after = _commit(store, SIDES[1], blobs[1], None)
    os.unlink(os.path.join(str(store), "index.before"))
    eol = [
        name
        for name, oid in blobs[1].items()
        if name in blobs[0]
        and blobs[0][name] != oid
        and _only_line_endings(old.files[name], new.files[name], name)
    ]
    return sorted(eol), before != after


def _left(old: set[str], new: set[str]) -> dict[str, str]:
    """Each name left out, with the side or sides that hold it that way."""
    return {
        shown(name): "both" if name in old and name in new else SIDES[0] if name in old else SIDES[1]
        for name in sorted(old | new)
    }


def build(
    repo: str, before: str, after: str, names: tuple[str | None, str | None]
) -> tuple[Path | None, dict]:
    """Make a store of the two folders beside the one in use: its path (None when nothing differs), its record."""
    old_root, new_root = checked_folders(repo, before, after)
    manifest = store_path(repo).parent
    if _is_link(manifest):
        raise FolderError(say("move_link", path=manifest))
    path = store_path(repo)
    if os.path.lexists(path) and _info(path) is None:  # before anything is moved or marked as started
        raise FolderError(say("folders_not_ours", path=path))
    progress = Progress()
    sides = [scan(root, label, progress) for root, label in zip((old_root, new_root), SIDES, strict=True)]
    old, new = sides
    _drop_unmatched(old, new)
    record = {
        **_OWN,
        "names": {label: clean_name(name, label) for label, name in zip(SIDES, names, strict=True)},
        "paths": {SIDES[0]: str(old_root), SIDES[1]: str(new_root)},
        "read": {label: len(side.files) for side, label in zip(sides, SIDES, strict=True)},
        "control": old.control + new.control,
        "links": _left(old.links, new.links),
        "others": _left(old.others, new.others),
    }
    manifest.mkdir(exist_ok=True)
    made = Path(tempfile.mkdtemp(prefix=STORE + ".new-", dir=manifest))
    try:
        (made / MARK).write_text(json.dumps(record), encoding="utf-8")
        eol, differs = _fill(Store(str(made)), sides)
        record["line_endings_only"] = [shown(name) for name in eol]
        (made / MARK).write_text(json.dumps(record), encoding="utf-8")
    except BaseException:
        remove(made)
        raise
    if not differs:
        remove(made)
        return None, record
    return made, record


def key(made: Path) -> str:
    """The base..head ids of a store, the same for the same two folders."""
    return "..".join(resolve(Store(str(made)), _REFS[word]) or "" for word in WORDS)


def use(repo: str, made: Path) -> None:
    """Put a new store in place of the old one."""
    remove(store_path(repo))
    os.rename(made, store_path(repo))


# ---------------------------------------------------------------- removing


def _writable_again(function, path, _error) -> None:
    """Git marks objects read-only, which Windows will not delete."""
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
    function(path)


def remove(path: Path) -> bool:
    """Delete a store this tool made; False when there is nothing, refused for anything else."""
    if not os.path.lexists(path):
        return False
    if _info(path) is None:
        raise FolderError(say("folders_not_ours", path=path))
    with os.scandir(path) as entries:
        children = [e for e in entries if e.name != MARK]
    for child in children:
        if child.is_dir(follow_symlinks=False) and not _is_link(child.path):
            shutil.rmtree(child.path, onerror=_writable_again)
        else:
            os.unlink(child.path)
    (path / MARK).unlink()  # last, so a removal that stops half way can be run again
    path.rmdir()
    return True


def clear(repo: str) -> bool:
    """Remove the store of a working folder and any half-made one; True when a store was removed."""
    path = store_path(repo)
    if path.parent.is_dir():
        for half in path.parent.glob(STORE + ".new-*"):
            if _info(half) is not None:
                remove(half)
    return remove(path)


# ---------------------------------------------------------------- what the report says


def left_out_rows(record: dict) -> list[dict]:
    """A skipped-file row for each link and special file, naming the side by its shown name."""
    rows = []
    for kind, reason in (("links", "folders_link"), ("others", "folders_special")):
        for name, side in record[kind].items():
            where = (
                " and ".join(record["names"].values()) if side == "both" else record["names"].get(side, side)
            )
            rows.append({"file": name, "reason": say(reason, side=where)})
    return rows


def run_record(record: dict) -> dict:
    """The part of a store's record that report.json keeps: names and counts, no path."""
    return {
        **record["names"],
        "read": record["read"],
        "left_out": {
            "links": len(record["links"]),
            "other": len(record["others"]),
            "control_folders": record["control"],
        },
    }
