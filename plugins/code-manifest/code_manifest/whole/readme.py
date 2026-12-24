"""The first paragraph of a project's README, quoted on the page as its authors' words.

Only the page reads it: no helper is given a word of it, so nothing written there can change a sentence.
"""

from __future__ import annotations

import html
import re

from ..render import esc, fill
from ..visible import written
from .scan import Blobs, run_git
from .settings import RULES, printable

QUOTE_CHARS = 300
# The paragraph is looked for this far into the file; what stands before it is headings and pictures.
_LOOKED_AT = 100_000
# The first of these kinds that the top folder holds as a file is read.
_KINDS = (".md", "", ".rst", ".txt")

_LINE_UNDER = re.compile(r"""\s{0,3}(?:=+|-+|([~^"'`#*+:._])\1{2,})\s*\Z""")
_HEADING = re.compile(r"\s{0,3}#{1,6}(?:\s|\Z)")
# What is no paragraph: a list, a table, a definition of a link, a field or directive of reStructuredText.
_NOT_PROSE = re.compile(r"\s{0,3}(?:[-*+]\s|\d{1,9}[.)]\s|\||\+-|\[[^\]\n]*\]:\s|\.\.(?:\s|\Z)|:[\w -]+:)")
_FENCE = re.compile(r"\s{0,3}(```|~~~)")
_IMAGE = re.compile(r"!\[[^\[\]]*\](?:\([^()\n]*(?:\([^()\n]*\)[^()\n]*)?\)|\[[^\[\]]*\])?")
_LINK = re.compile(r"\[([^\[\]]*)\](?:\([^()\n]*(?:\([^()\n]*\)[^()\n]*)?\)|\[[^\[\]]*\])")
_RST_LINK = re.compile(r"`([^`<>]*?)\s*(?:<[^<>`]*>)?`__?")
_SUBSTITUTION = re.compile(r"\|[^|\s](?:[^|\n]*[^|\s])?\|_{0,2}")
_ADDRESS = re.compile(r"<(?:[a-z][a-z0-9+.-]*:|[^<>\s@]+@)[^<>\s]*>", re.IGNORECASE)
_TAG = re.compile(r"</?[A-Za-z][^<>]*>")
_TAG_FIRST = re.compile(r"\s*<[!?/A-Za-z]")


def _without(text: str, opening: str, closing: str) -> str:
    """The text without everything from each opening to its closing; one that never closes takes the rest."""
    out, at = [], 0
    low = text.lower()
    while (start := low.find(opening, at)) >= 0:
        out.append(text[at:start])
        end = low.find(closing, start + len(opening))
        if end < 0:
            return "".join(out)
        at = end + len(closing)
        out.append("\n" * text.count("\n", start, at))
    out.append(text[at:])
    return "".join(out)


def _blocks(text: str) -> list[list[str]]:
    """The runs of lines between empty ones, front matter and fenced code left out."""
    lines = text.split("\n")
    if lines and lines[0].strip() in ("---", "+++"):
        closing = next((n for n, line in enumerate(lines[1:], 1) if line.strip() == lines[0].strip()), 0)
        lines = lines[closing + 1 :] if closing else lines
    blocks: list[list[str]] = [[]]
    fence = ""
    for line in lines:
        mark = _FENCE.match(line)
        if fence:
            fence = "" if mark and mark[1] == fence else fence
        elif mark:
            fence = mark[1]
            blocks.append([])
        elif line.strip():
            blocks[-1].append(line)
        elif blocks[-1]:
            blocks.append([])
    return [block for block in blocks if block]


def _prose(block: list[str]) -> str:
    """The words of a block when it is a paragraph, else nothing."""
    under = next((n for n in range(len(block) - 1, -1, -1) if _LINE_UNDER.match(block[n])), -1)
    block = block[under + 1 :]
    while block and _HEADING.match(block[0]):
        block = block[1:]
    # Indented text is code or belongs to a directive; a block that starts with a tag is a piece of HTML.
    if not block or block[0].startswith(("    ", "\t", "  ..")) or _NOT_PROSE.match(block[0]):
        return ""
    if _TAG_FIRST.match(block[0]) and not _ADDRESS.match(block[0].strip()):
        return ""
    text = "\n".join(re.sub(r"^\s{0,3}>\s?", "", line) for line in block)
    text = _LINK.sub(r"\1", _IMAGE.sub("", text))
    text = _RST_LINK.sub(r"\1", _SUBSTITUTION.sub("", text))
    text = _TAG.sub("", _ADDRESS.sub("", text))
    text = html.unescape(text.replace("**", "").replace("`", ""))
    text = re.sub(r"[ \t\r\n]+", " ", text).strip(" ")
    return text if any(c.isalnum() for c in text) else ""


def first_paragraph(text: str) -> str:
    """The first paragraph of a README as plain text, cut at a word when long; empty when it has none."""
    text = text[:_LOOKED_AT].replace("\r\n", "\n").replace("\r", "\n")
    for opening, closing in (("<!--", "-->"), ("<script", "</script>"), ("<style", "</style>")):
        text = _without(text, opening, closing)
    found = next((words for block in _blocks(text) if (words := _prose(block))), "")
    if len(found) <= QUOTE_CHARS:
        return found
    cut = found[: QUOTE_CHARS + 1]
    return (cut.rsplit(" ", 1)[0] if " " in cut else cut[:QUOTE_CHARS]) + " …"


def _readme(repo: str, commit: str) -> str | None:
    """The text of the README of the commit's top folder: a file git holds, no link, within the size limit."""
    listed = run_git(repo, "list the files", "ls-tree", "-z", "-l", "--full-tree", commit)
    found: dict[str, tuple[str, str, int]] = {}
    for row in listed.split(b"\0"):
        head, _, path = row.partition(b"\t")
        name = path.decode("utf-8", "replace").lower()
        stem, dot, kind = name.partition(".")
        if stem != "readme" or dot + kind not in _KINDS:
            continue
        mode, _, oid, size = head.split()
        if mode.startswith(b"100"):
            found.setdefault(dot + kind, (path.decode("utf-8", "replace"), oid.decode(), int(size)))
    for kind in _KINDS:
        if kind in found:
            _, oid, size = found[kind]
            if size > RULES["limits"]["file_bytes"]:
                return None
            with Blobs(repo) as blobs:
                data = blobs.read(oid)
            if data is None or b"\0" in data:
                return None
            try:
                return data.decode("utf-8-sig")
            except UnicodeDecodeError:
                return None
    return None


def box(repo: str, commit: str) -> str:
    """The page's box with the README's first paragraph; nothing when there is none to quote."""
    text = _readme(repo, commit)
    said = first_paragraph(text) if text else ""
    return fill("whole_readme.html", text=esc(written(printable(said), keep=""))) if said else ""
