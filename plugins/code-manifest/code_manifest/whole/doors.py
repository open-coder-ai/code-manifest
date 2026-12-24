"""The doors of one whole file, read by the signals a change report uses, by the file's name."""

from __future__ import annotations

from ..doors import HELD, hits, kind_of
from .settings import RULES


def too_long(text: str, file: str) -> bool:
    """True for a package.json so long that the reader, which searches it once per package, takes minutes."""
    return kind_of(file) == "package-json" and text.count("\n") > RULES["limits"]["doors_json_lines"]


def doors(text: str, file: str) -> tuple[list, list, list]:
    """(id, line) without the held kinds, in line order; (package, line) named; (line, what) of wide rights.

    A change report shows one line for an instruction file that says something new; so does this.
    """
    seen = hits(text, file)[0]
    packages = sorted(
        {(h.key[1], h.line) for h in seen if h.door == "new-package" and h.key[0] == "installed"}
    )
    found = {(hit.door, hit.line) for hit in seen if hit.door not in HELD}
    rules = [line for door, line in found if door == "agent-rules"]
    if rules:
        found = {pair for pair in found if pair[0] != "agent-rules"} | {("agent-rules", min(rules))}
    rights = sorted({(h.line, h.key[0]) for h in seen if h.door == "access-wider"})
    return sorted(found, key=lambda pair: (pair[1], pair[0])), packages, rights
