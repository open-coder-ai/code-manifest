"""The functions in batches, the prompt of a batch, and the checking of an answer."""

from __future__ import annotations

import hashlib
import io
import json
import re
import tokenize
from dataclasses import dataclass

from ..text import substitute
from ..words import scan as judging
from .keep import Store, key
from .scan import Blobs, File, Function, Scan, decoded
from .settings import PROMPT, RULES, hidden, printable

_BATCH = RULES["batch"]
_ANSWER = RULES["answer"]
_LEANS = [re.compile(p, re.IGNORECASE) for p in _ANSWER["leans"]]
TOO_LONG = f"longer than the {_BATCH['lines']} lines one batch shows"


@dataclass
class Item:
    """One function with the name its sentence is kept under."""

    function: Function
    key: str
    part: int
    state: str = "waiting"  # explained, waiting or not explained
    why: str = ""


def items(repo: str, scan: Scan, groups: list[list[str]], store: Store, writer: str) -> list[Item]:
    """Every function of the files to explain, part by part, with what is already known of it."""
    files = {f.name: f for f in scan.explained}
    out = []
    with Blobs(repo) as blobs:
        for part, names in enumerate(groups, 1):
            for f in (files[name] for name in names if name in files):
                lines = decoded(blobs.read(f.oid)).split("\n")
                out += [_known(store, Item(fn, key(fn, lines, writer), part)) for fn in f.functions]
    return out


def _known(store: Store, item: Item) -> Item:
    """The item with its state as the kept records say it."""
    if sentence(store, item):
        item.state = "explained"
    elif len(item.function.own_lines()) > _BATCH["lines"]:
        item.state, item.why = "not explained", TOO_LONG
    else:
        tries = store.read("tries", item.key) or {}
        if tries.get("n", 0) >= _ANSWER["max_asks"]:
            item.state, item.why = "not explained", str(tries.get("why", ""))
    return item


def sentence(store: Store, item: Item) -> tuple[str, int] | None:
    """The kept sentence of a function and the line it cites now; None when none holds."""
    record = store.read("kept", item.key) or {}
    text, offset = record.get("text"), record.get("offset")
    own = item.function.own_lines()
    if not isinstance(text, str) or type(offset) is not int or not 0 <= offset < len(own) or fault(text):
        return None
    return text, own[offset]


def by_session(read) -> bool:
    """True when any kept sentence was written by a session and not by a helper."""
    return any((read.store.read("kept", x.key) or {}).get("by") == "session" for x in read.items)


def batches(every: list[Item]) -> list[list[Item]]:
    """All functions that fit a batch, cut the same way whatever is kept; one per kept name."""
    out: list[list[Item]] = []
    seen = set()
    lines = covered = 0
    here = None
    for item in every:
        fn = item.function
        if item.key in seen or item.why == TOO_LONG:
            continue
        seen.add(item.key)
        if here != (item.part, fn.file):
            covered = 0
        own = max(0, fn.end - max(fn.line - 1, covered))
        full = out and (len(out[-1]) >= _BATCH["functions"] or lines + own > _BATCH["lines"])
        if not out or full or here is None or here[0] != item.part:
            out.append([])
            lines = 0
        out[-1].append(item)
        here = (item.part, fn.file)
        lines += own
        covered = max(covered, fn.end)
    return out


def _without_comments(lines: list[str], language: str) -> list[str]:
    """The lines with comments cut, each line keeping its number."""
    out = list(lines)
    if language == "python":
        try:
            for token in tokenize.generate_tokens(io.StringIO("\n".join(lines)).readline):
                if token.type == tokenize.COMMENT:
                    row, column = token.start
                    out[row - 1] = out[row - 1][:column].rstrip()
        except (tokenize.TokenError, SyntaxError, ValueError):
            return lines
        return out
    marks = ("#",) if language == "shell" else ("//", "/*", "*")
    return ["" if line.lstrip().startswith(marks) else line for line in out]


def _spans(functions: list[Function]) -> list[tuple[int, int]]:
    """The line ranges that hold these functions, touching ones joined."""
    out: list[tuple[int, int]] = []
    for fn in sorted(functions, key=lambda f: f.line):
        if out and fn.line <= out[-1][1] + 1:
            out[-1] = out[-1][0], max(out[-1][1], fn.end)
        else:
            out.append((fn.line, fn.end))
    return out


def _source(repo: str, asked: list[Item], scan: Scan) -> list[str]:
    """The numbered source of the asked functions, with a file's head and tail when there is room."""
    files: dict[str, File] = {f.name: f for f in scan.explained}
    by_file: dict[str, list[Function]] = {}
    for item in asked:
        by_file.setdefault(item.function.file, []).append(item.function)
    shown = []
    with Blobs(repo) as blobs:
        for name, functions in by_file.items():
            f = files[name]
            lines = decoded(blobs.read(f.oid)).removesuffix("\n").split("\n")
            if PROMPT["cut_comments"]:
                lines = _without_comments(lines, f.language)
            spans = _spans(functions)
            first = 1 if functions[0] == f.functions[0] else spans[0][0]
            last = len(lines) if functions[-1] == f.functions[-1] else max(end for _, end in spans)
            shown.append((name, lines, spans, (first, last)))
    room = sum(last - first + 1 for *_, (first, last) in shown) <= _BATCH["lines"]
    out = []
    width = _BATCH["line_chars"]
    for name, lines, spans, whole in shown:
        for first, last in [whole] if room else spans:
            out.append(f"=== {printable(name)} (lines {first} to {last})")
            out += [
                f"{n} {printable(lines[n - 1][:width], keep=chr(9))}{' ...' * (len(lines[n - 1]) > width)}"
                for n in range(first, last + 1)
            ]
    return out


def prompt(repo: str, asked: list[Item], scan: Scan) -> str:
    """The prompt for these functions; what the repository wrote stays between the two marker lines."""
    listed = [
        f"{i} | {printable(x.function.file)} | {printable(x.function.name)} | "
        f"{x.function.line}-{x.function.end}"
        for i, x in enumerate(asked, 1)
    ]
    source = _source(repo, asked, scan)
    body = "\n".join(listed + source)
    mark = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
    while mark in body:
        mark = hashlib.sha256(mark.encode("ascii")).hexdigest()[:16]
    return substitute("\n".join(PROMPT["lines"]), mark=mark, list="\n".join(listed), source="\n".join(source))


def fault(text: str) -> str:
    """Why a sentence is not kept; empty when it may be."""
    if not text.strip():
        return "no sentence"
    if len(text) > _ANSWER["max_chars"] or len(text.split()) > _ANSWER["max_words"]:
        return "too long"
    if any(hidden(c) for c in text):
        return "a hidden character or line break"
    if judging(text):
        return "it judges the code; say what the code does"
    if len(text.split()) < _ANSWER["min_words"]:
        return "too short"
    if any(p.search(text.strip()) for p in _LEANS):
        return "it leans on another sentence"
    return ""


def _entries(answer: str) -> list | None:
    """The entries of an answer's JSON; None when it holds none."""
    start = answer.find("{")
    try:
        data = json.JSONDecoder().raw_decode(answer[start:])[0] if start >= 0 else None
    except (ValueError, RecursionError):
        return None
    found = data.get("functions") if isinstance(data, dict) else None
    return found if isinstance(found, list) else None


def _checked(entries: list, record: dict) -> tuple[str, str, int]:
    """(why not, sentence, index of the cited line among the function's own) for one asked function."""
    if len(entries) != 1:
        return ("not answered" if not entries else "answered more than once"), "", 0
    line, text = entries[0].get("line"), entries[0].get("text")
    if not isinstance(text, str):
        return "no sentence", "", 0
    if type(line) is not int or not record["line"] <= line <= record["end"]:
        return "the line is not inside the function", "", 0
    if why := fault(text.strip()):
        return why, "", 0
    holes = tuple((a, b) for a, b in record["holes"])
    own = Function("", "", record["line"], record["end"], holes).own_lines()
    return "", text.strip(), max(i for i, n in enumerate(own) if n <= line)


def take(store: Store, asked: dict, answer: str, session: bool = False) -> dict:
    """Keep the good sentences of an answer; count one failed ask for each other asked function."""
    entries = _entries(answer)
    by_id: dict[int, list] = {}
    for entry in entries or []:
        if isinstance(entry, dict) and type(entry.get("id")) is int:
            by_id.setdefault(entry["id"], []).append(entry)
    ids = {record["id"] for record in asked["functions"]}
    result = {"kept": 0, "again": [], "not_explained": [], "not_asked": len(set(by_id) - ids)}
    result["unreadable"] = entries is None
    for record in asked["functions"]:
        why, text, offset = _checked(by_id.get(record["id"], []), record)
        if not why:
            kept = {"text": text, "offset": offset}
            # What the session wrote itself is not what was measured.
            store.write("kept", record["key"], kept | ({"by": "session"} if session else {}))
            store.drop("tries", record["key"])
            result["kept"] += 1
            continue
        n = (store.read("tries", record["key"]) or {}).get("n", 0) + 1
        store.write("tries", record["key"], {"n": n, "why": why})
        where = "again" if n < _ANSWER["max_asks"] else "not_explained"
        result[where].append({"id": record["id"], "why": why})
    return result
