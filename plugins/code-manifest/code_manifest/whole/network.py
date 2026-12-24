"""What the program can say of a file that uses the network: whose addresses it writes, and which lines only
make a client."""

from __future__ import annotations

import re

_TLDS = (
    "com|net|org|io|dev|ai|app|co|info|biz|cloud|edu|gov|uk|de|fr|in|jp|cn|ru|eu|us|me|tech|xyz|site|online"
)
_TLDS += "|internal|lan|local|invalid|example|test|zip|mov|top|shop|club|live|pro|cc|tk|pw"
_URL = re.compile(
    r"(?<![\w+.-])[a-z][a-z0-9+.-]{1,20}://(?:[^\s/\"'<>`@]{0,100}@)?(\[[^\]\s]{0,60}\]|[^\s/\"'<>`?#:)]{0,200})"
)
_IPV4 = re.compile(r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?![\w.])")
_NAMED = re.compile(rf"[\"'](localhost|::1|(?:[\w-]{{1,60}}\.){{1,8}}(?:{_TLDS}))(?::\d{{1,5}})?[\"'/]")
# A client made with nothing to reach: no address, nothing sent.
_CLIENT = re.compile(
    r"\bHttpClient\.(?:newHttpClient|newBuilder)\s*\(\s*\)|\bnew\s+(?:HttpClient|WebClient|Socket)\s*\(\s*\)"
)
_REACHES = re.compile(r"://|\.(?:send|sendAsync|connect|openStream|Get\w*Async|Post\w*Async|Send\w*Async)\b")


def own_only(text: str) -> bool:
    """True when the file writes an address, and each one it writes is this computer's own."""
    hosts = [h.strip("[]").lower() for found in (_URL, _IPV4, _NAMED) for h in found.findall(text)]
    return bool(hosts) and all(h in ("localhost", "::1") or h.startswith("127.") for h in hosts)


def without_clients(found: list[tuple[str, int]], text: str) -> list[tuple[str, int]]:
    """The places without the lines that only make a client, where the file has another network line."""
    rows = text.split("\n")
    only = {
        (door, line)
        for door, line in found
        if door == "net-out" and _CLIENT.search(rows[line - 1]) and not _REACHES.search(rows[line - 1])
    }
    other = any(door == "net-out" and (door, line) not in only for door, line in found)
    return [pair for pair in found if pair not in only] if other else found
