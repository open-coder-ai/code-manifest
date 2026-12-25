"""A file that fetches something, writes it under a name and then runs that name: said at the line that runs."""

from __future__ import annotations

import re

_FETCH = re.compile(r"\b(?:http\.Get|GetByteArrayAsync|GetStreamAsync|DownloadFile|urlretrieve)\s{0,9}\(")
_NAME = r"(\"[^\"\n]{1,200}\"|[A-Za-z_]\w{0,60})"
_WRITE = re.compile(
    rf"\b(?:os\.OpenFile|os\.WriteFile|os\.Create|WriteAllBytes(?:Async)?|createWriteStream|writeFileSync)"
    rf"\s{{0,9}}\(\s{{0,9}}{_NAME}"
)
_RUN = re.compile(
    rf"\b(?:exec\.Command|Process\.Start|execFileSync|execFile|spawnSync|spawn)\s{{0,9}}\(\s{{0,9}}{_NAME}"
)


def runs_fetched(text: str) -> list[tuple[str, int]]:
    """(name, line) of each place that runs what the file fetched and wrote under that name."""
    if not _FETCH.search(text):
        return []
    written = {found[1] for found in _WRITE.finditer(text)}
    out, line, done = [], 1, 0
    # The lines are counted onward from the last place, so that many places cost one reading.
    for found in _RUN.finditer(text):
        if found[1] in written:
            line += text.count("\n", done, found.start())
            done = found.start()
            out.append((found[1], line))
    return out
