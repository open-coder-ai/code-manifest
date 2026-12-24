"""What is kept under REPO/.code-manifest/whole: sentences, failed asks and prompts awaiting an answer.

Every file name written here is a fixed word, a batch number or a hash; none comes from the repository.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from .. import outfile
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

    def earlier(self, name: str) -> bool:
        """True when a sentence is kept under this name with no mark at all, as earlier versions wrote it."""
        path = self._path("kept", name)
        try:
            found = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        except (OSError, ValueError, RecursionError):
            return False
        return isinstance(found, dict) and "text" in found and "seal" not in found

    def write(self, kind: str, name: str, record: dict) -> None:
        """Write one record whole or not at all, so that a stop leaves nothing half written."""
        data = json.dumps(sealed(kind, name, record)).encode("ascii")
        self._put(self._path(kind, name), data, outfile.record())

    def write_text(self, name: str, text: str) -> None:
        """Write the page of the folder itself, whole or not at all."""
        self._put(self.root / name, text.encode("utf-8"), outfile.page)

    def _put(self, path: Path, data: bytes, ours: outfile.Ours) -> None:
        repo = self.root.parent.parent
        outfile.write(path, data, below=repo, ours=ours)
        ignore = self.root / ".gitignore"
        if not os.path.lexists(ignore):
            outfile.write(ignore, b"*\n", below=repo, ours=outfile.any_content)  # only when absent

    def drop(self, kind: str, name: str) -> None:
        """Remove one record when it is there."""
        outfile.remove(self._path(kind, name), below=self.root.parent.parent, ours=outfile.record())

    def asked(self) -> list[int]:
        """The batches whose prompt still waits for an answer."""
        folder = self.root / "asked"
        return sorted(int(p.stem) for p in folder.glob("*.json") if p.stem.isdecimal())
