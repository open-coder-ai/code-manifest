"""A mark on every kept record that only this computer can make.

A record counts when its mark fits: one that arrived with a copied or unpacked folder does not. The secret is
in the person's own settings folder, never in the repository, so it outlasts a plugin update, and a
repository that is moved keeps its records. Each person has their own.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
from pathlib import Path

from .settings import WholeError, message

_SECRET = re.compile(r"[0-9a-f]{64}")


def secret_path() -> Path:
    """Where the secret is kept. A relative setting is not followed: it could lead into the looked-at folder."""
    given = os.environ.get("APPDATA" if os.name == "nt" else "XDG_CONFIG_HOME", "")
    base = Path(given) if os.path.isabs(given) else Path.home() / ".config"
    return base / "code-manifest" / "secret"


def _make(path: Path) -> None:
    """Write a new secret for this person, unless another run has just done it."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(handle, "w", encoding="ascii") as out:
        out.write(secrets.token_hex(32))
    try:
        os.link(temporary, path)
    except FileExistsError:
        pass
    except OSError:  # a file system without hard links
        os.replace(temporary, path)
        return
    os.unlink(temporary)


def _secret() -> bytes:
    path = secret_path()
    try:
        if not path.exists():
            _make(path)
        found = path.read_text(encoding="ascii").strip()
    except (OSError, ValueError) as exc:
        raise WholeError(message("no_secret", path=path)) from exc
    if not _SECRET.fullmatch(found):
        raise WholeError(message("no_secret", path=path))
    return bytes.fromhex(found)


def _mark(kind: str, name: str, record: dict) -> str:
    said = json.dumps([kind, name, record], sort_keys=True).encode("ascii")
    return hmac.new(_secret(), said, hashlib.sha256).hexdigest()


def sealed(kind: str, name: str, record: dict) -> dict:
    """The record with its mark, which holds its kind and name too."""
    return {**record, "seal": _mark(kind, name, record)}


def unsealed(kind: str, name: str, found: object) -> dict | None:
    """The record without its mark; None when it has none that fits."""
    if not isinstance(found, dict):
        return None
    given = found.pop("seal", None)
    if not isinstance(given, str) or not given.isascii():
        return None
    return found if hmac.compare_digest(given, _mark(kind, name, found)) else None
