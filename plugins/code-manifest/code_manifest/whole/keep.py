"""What is kept under REPO/.code-manifest/whole: sentences, failed asks and prompts awaiting an answer.

Every file name written here is a fixed word, a batch number or a hash; none comes from the repository.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from ..links import is_link
from .scan import Function, run_git
from .seal import sealed, unsealed
from .settings import PROMPT, RULES, WholeError, message


def key(function: Function, lines: list[str], writer: str) -> str:
    """The name a function's sentence is kept under: its own text, path, name, prompt and writer."""
    holes = {first for first, _ in function.holes}
    text = ["<function>" if n in holes else lines[n - 1] for n in function.own_lines()]
    said = [PROMPT["version"], PROMPT["cut_comments"], writer, function.file, function.name, text]
    # Shortened so that the file's path stays short enough for Windows.
    return hashlib.sha256(json.dumps(said).encode("ascii")).hexdigest()[:40]


def check_writer(writer: str) -> str:
    """A writer's name, refused when it holds anything but plain text."""
    most = RULES["limits"]["writer_chars"]
    if not writer or len(writer) > most or not writer.isprintable():
        raise WholeError(message("writer", most=most))
    return writer


class Store:
    """The folder .code-manifest/whole of a repository; nothing outside it is written."""

    def __init__(self, repo: str):
        base = Path(repo)
        self.root = base / ".code-manifest" / "whole"
        if run_git(repo, "list the kept files", "ls-files", "-z", "--", ":(icase).code-manifest/whole"):
            raise WholeError(message("tracked_store"))
        for folder in (
            base / ".code-manifest",
            self.root,
            *(self.root / n for n in ("kept", "tries", "asked", "front")),
        ):
            self._no_link(folder)

    @staticmethod
    def _no_link(path: Path) -> None:
        if is_link(path):
            raise WholeError(message("link", path=path))

    def _path(self, kind: str, name: str) -> Path:
        path = self.root / kind / (name + ".json")
        self._no_link(path)
        return path

    def read(self, kind: str, name: str) -> dict | None:
        """One record; None when there is none, it cannot be read or it was not written on this computer."""
        path = self._path(kind, name)
        try:
            if not path.is_file():
                return None
            found = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return None
        return unsealed(kind, name, found)

    def write(self, kind: str, name: str, record: dict) -> None:
        """Write one record whole or not at all, so that a stop leaves nothing half written."""
        path = self._path(kind, name)
        self._ready(path.parent)
        handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(sealed(kind, name, record), out)
        os.replace(temporary, path)

    def write_text(self, name: str, text: str) -> None:
        """Write one file of the folder itself, whole or not at all."""
        path = self.root / name
        self._no_link(path)
        self._ready(self.root)
        handle, temporary = tempfile.mkstemp(dir=self.root, suffix=".tmp")
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
            out.write(text)
        os.replace(temporary, path)

    def _ready(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        ignore = self.root / ".gitignore"
        if not os.path.lexists(ignore):
            ignore.write_bytes(b"*\n")

    def drop(self, kind: str, name: str) -> None:
        """Remove one record when it is there."""
        self._path(kind, name).unlink(missing_ok=True)

    def asked(self) -> list[int]:
        """The batches whose prompt still waits for an answer."""
        folder = self.root / "asked"
        return sorted(int(p.stem) for p in folder.glob("*.json") if p.stem.isdecimal())
