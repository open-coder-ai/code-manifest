"""The first full paragraph of a project's README, quoted on the page as its authors' words.

Only the page reads it: no helper is given a word of it, so nothing written there can change a sentence.
"""

from __future__ import annotations

import html
import re
from itertools import islice

from ..render import esc, fill
from ..visible import written
from .scan import Blobs, run_git
from .settings import RULES, printable

QUOTE_CHARS = 300
# A paragraph that says nothing about anything is passed over when one of these first ones does better.
_PARAGRAPHS = 8
_ASIDE_WORDS = 6
_ROW_WORDS = 4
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
# One "*" or "_" on each side of words, not inside a name and not standing alone as a sign.
_EMPHASIS = [
    re.compile(rf"(?<![\w{mark}]){mark}(?=[^\s{mark}])([^{mark}\n]*?[^\s{mark}]){mark}(?![\w{mark}])")
    for mark in (r"\*", "_")
]
# A <p> that opens a line; one indented like code after an empty line is code.
_P_OPEN = re.compile(r"^(?:(?<!\n\n) {4,}| {0,3})<p(?=[\s/>])[^<>]*>", re.IGNORECASE | re.MULTILINE)
_ANCHOR = re.compile(r"<a\b[^<>]*>[^<]*(?:<(?!/a>)[^<]*)*</a>", re.IGNORECASE)
_BREAK = re.compile(r"<br\b[^<>]*>", re.IGNORECASE)
# The whole of a paragraph in emphasis or in brackets.
_WRAPPED = re.compile(
    r"(?:(\*{1,3}|_{1,3})(?:(?!\1).)+\1|\([^()]*(?:\([^()]*\)[^()]*)*\)|\[[^\[\]]*\]|（[^（）]*）)\Z"
)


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


def _paragraph_tags(text: str) -> str:
    """Each closed <p> as a paragraph of its own words, on one line; one of links and pictures only says none.

    One that is never closed stays a piece of HTML.
    """
    low = text.lower()
    out, at = [], 0
    for found in _P_OPEN.finditer(text):
        if found.start() < at:
            continue
        end = low.find("</p>", found.end())
        if end < 0:
            break
        inner = " ".join(_IMAGE.sub("", _BREAK.sub(" ", text[found.end() : end])).split("\n"))
        rest = _TAG.sub("", _ANCHOR.sub("", inner))
        # A row of links keeps its bars, so that it reads as a row; links alone say nothing.
        words = (
            _TAG.sub("", inner).strip()
            if any(c.isalnum() for c in rest) or "|" in rest or "·" in rest
            else ""
        )
        out += (text[at : found.start()], "\n\n", words, "\n\n")
        at = end + len("</p>")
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


def _prose(block: list[str]) -> tuple[str, bool]:
    """The words of a block when it is a paragraph, else none; and whether all of it is set aside."""
    under = next((n for n in range(len(block) - 1, -1, -1) if _LINE_UNDER.match(block[n])), -1)
    block = block[under + 1 :]
    while block and _HEADING.match(block[0]):
        block = block[1:]
    # Indented text is code or belongs to a directive; a block that starts with a tag is a piece of HTML.
    if not block or block[0].startswith(("    ", "\t", "  ..")) or _NOT_PROSE.match(block[0]):
        return "", False
    if _TAG_FIRST.match(block[0]) and not _ADDRESS.match(block[0].strip()):
        return "", False
    text = "\n".join(re.sub(r"^\s{0,3}>\s?", "", line) for line in block)
    text = _LINK.sub(r"\1", _IMAGE.sub("", text))
    text = _RST_LINK.sub(r"\1", _SUBSTITUTION.sub("", text))
    text = _TAG.sub("", _ADDRESS.sub("", text))
    text = re.sub(r"[ \t\r\n]+", " ", text).strip(" ")
    wrapped = bool(_WRAPPED.match(text))
    text = text.replace("**", "").replace("`", "")
    for emphasis in _EMPHASIS:
        text = emphasis.sub(r"\1", text)
    text = re.sub(r" +", " ", html.unescape(text)).strip(" ")
    return (text, wrapped) if any(c.isalnum() for c in text) else ("", False)


def _words(text: str) -> int:
    return sum(any(c.isalnum() for c in word) for word in text.split())


def _row(text: str) -> bool:
    """A row of links or of languages: short pieces between bars or dots, none of them a sentence."""
    pieces = [piece.strip() for piece in re.split(r"[|·]", text) if piece.strip()]
    if len(pieces) < 2:
        return False
    return all(
        _words(piece) <= _ROW_WORDS and (piece.endswith("...") or not piece.endswith((".", "!", "?", "。")))
        for piece in pieces
    )


def _says_little(text: str, wrapped: bool) -> bool:
    """A short aside, a row, or a lead-in to what follows."""
    aside = wrapped and _words(text) < _ASIDE_WORDS
    return aside or _row(text) or text.endswith((":", "："))


def _chosen(paragraphs: list[tuple[str, bool]]) -> str:
    """The first paragraph that is a sentence about something; else the first that is no row."""
    better = (text for text, wrapped in paragraphs if not _says_little(text, wrapped))
    return next(better, "") or next((text for text, _ in paragraphs if not _row(text)), "")


def first_paragraph(text: str) -> str:
    """The first full paragraph of a README as plain text, cut at a word when long; empty when it has none."""
    text = text[:_LOOKED_AT].replace("\r\n", "\n").replace("\r", "\n")
    for opening, closing in (("<!--", "-->"), ("<script", "</script>"), ("<style", "</style>")):
        text = _without(text, opening, closing)
    text = _paragraph_tags(text)
    paragraphs = (said for block in _blocks(text) if (said := _prose(block))[0])
    found = _chosen(list(islice(paragraphs, _PARAGRAPHS)))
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
