"""The front page's sentences: the prompt, the check of an answer, and the kept record.

The writer sees only sentences and what the program counted, never the code. A sentence that names no part
or function it stands on, or one that does not exist, is not kept.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from fnmatch import fnmatchcase

from ..text import substitute
from .batch import Item, fault, sentence
from .calls import calls, startable
from .parts import import_uses, label
from .scan import Blobs, decoded
from .settings import FRONT, printable

_LIMITS = FRONT["limits"]
_PART = re.compile(r"part ([0-9]{1,3})")
PERSON = FRONT["person"]
_SAME_NAME = 20


def sentences(read) -> list[tuple[Item, str, int]]:
    """Every explained function with its sentence and cited line."""
    out = []
    for item in read.items:
        if found := sentence(read.store, item):
            out.append((item, *found))
    return out


def basis(read) -> str:
    """A name for what the front page is written from; another one means it is written again."""
    said = [FRONT["version"], read.writer, len(read.parts)]
    said += [(item.key, text) for item, text, _ in sentences(read)]
    return hashlib.sha256(json.dumps(said).encode("ascii")).hexdigest()[:40]


def load(read) -> dict | None:
    """The kept front page; None when there is none for these sentences."""
    record = read.store.read("front", "page")
    return record if record and record.get("basis") == basis(read) else None


def part_uses(read) -> set[tuple[int, int]]:
    """(part, part it imports from)."""
    where = {name: n for n, names in enumerate(read.parts, 1) for name in names}
    found = set()
    for a, b in import_uses(read.scan.code()):
        if a in where and b in where and where[a] != where[b]:
            found.add((where[a], where[b]))
    return found


def facts(read) -> list[str]:
    """What the program counted and the names of files that start things; nothing the files say."""
    found = read.scan
    names = [f.name for f in found.code()] + [name for name, _, _ in found.set_aside] + found.unknown
    out = []
    for title, patterns in FRONT["starts"].items():
        hit = sorted(n for n in names if any(fnmatchcase(n, p) or fnmatchcase(n, "*/" + p) for p in patterns))
        if hit:
            out.append(f"{title}: {', '.join(hit[: _LIMITS['names']])}")
    packages = len({name for _, name, _ in found.packages})
    out.append(f"packages named in the files: {packages}")
    counts = Counter(door for _, door, _ in found.doors if door != "new-package")
    out += [f"lines that may be '{FRONT['door_words'][door]}': {n}" for door, n in sorted(counts.items())]
    return out


def prompt(read) -> str:
    """The front page's prompt: facts and sentences, the latter between two marker lines."""
    notes = []
    said = sentences(read)
    share = max(_LIMITS["notes_lines"] // max(len(read.parts), 1), 1)
    for n, names in enumerate(read.parts, 1):
        notes.append(f"## part {n}: {printable(label(names))}")
        mine = [(i, text) for i, text, _ in said if i.part == n]
        notes += [
            f"{printable(i.function.name)} ({printable(i.function.file)}): {text}" for i, text in mine[:share]
        ]
        if len(mine) > share:
            notes.append(f"(and {len(mine) - share} more functions not listed here)")
    uses = [f"part {a} uses part {b}" for a, b in sorted(part_uses(read))]
    known = [printable(f) for f in facts(read)]
    body = "\n".join([*known, *uses, *notes])
    mark = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
    while mark in body:
        mark = hashlib.sha256(mark.encode("ascii")).hexdigest()[:16]
    return substitute(
        "\n".join(FRONT["lines"]),
        mark=mark,
        parts=str(len(read.parts)),
        facts="\n".join([*known, *uses]),
        notes="\n".join(notes),
    )


def _names(read) -> dict[str, set[str]]:
    """Each function name with the files that hold it."""
    out: dict[str, set[str]] = {}
    for item in read.items:
        out.setdefault(item.function.name, set()).add(item.function.file)
    return out


def _text(value: object, most: int) -> str:
    """A plain short text; empty when it is not one."""
    if not isinstance(value, str):
        return ""
    value = value.strip()
    refused = ("a hidden character or line break", "it judges the code; say what the code does")
    if not value or len(value) > most or fault(value) in refused:
        return ""
    return value


def _claims(value: object, read, names: dict, dropped: list, what: str) -> list[dict]:
    """The sentences of a section whose every named part or function exists."""
    out = []
    for entry in value if isinstance(value, list) else []:
        if not isinstance(entry, dict):
            continue
        text = _text(entry.get("text"), _LIMITS["sentence_chars"])
        on = entry.get("on")
        if not text or not isinstance(on, list) or not on:
            dropped.append(f"{what}: no sentence, or it names nothing it stands on")
            continue
        known = [
            x
            for x in on[: _LIMITS["on"]]
            if isinstance(x, str)
            and (x in names or ((m := _PART.fullmatch(x)) and 1 <= int(m[1]) <= len(read.parts)))
        ]
        if len(known) != len(on[: _LIMITS["on"]]):
            dropped.append(f"{what}: it names a part or function that does not exist")
            continue
        out.append({"text": text, "on": known})
    return out[: _LIMITS["sentences"]]


def _bodies(read, wanted: set[str]) -> dict[str, list[tuple[str, str, int, int]]]:
    """(file text, language, first line, last line) of the functions with these names."""
    files = {f.name: f for f in read.scan.explained}
    out: dict[str, list[tuple[str, str, int, int]]] = {}
    with Blobs(read.repo) as blobs:
        texts: dict[str, str] = {}
        for item in read.items:
            fn = item.function
            if fn.name in wanted:
                if fn.file not in texts:
                    texts[fn.file] = decoded(blobs.read(files[fn.file].oid))
                body = texts[fn.file], files[fn.file].language, fn.line, fn.end
                # A name shared by very many functions is looked for in the first of them only.
                if len(out.setdefault(fn.name, [])) < _SAME_NAME:
                    out[fn.name].append(body)
    return out


def _called(name: str) -> str:
    """The word a call of this function is written with; a constructor is called by its class."""
    parts = re.split(r"\.|::", name)
    return parts[-2] if parts[-1] == "__init__" and len(parts) > 1 else parts[-1]


def _ways(value: object, read, names: dict, dropped: list) -> list[dict]:
    """The ways whose every step is a call the program can find in the caller's lines."""
    ways = [w for w in value if isinstance(w, dict)] if isinstance(value, list) else []
    ways = ways[: _LIMITS["ways"]]
    wanted = {
        s.get("from")
        for w in ways
        for s in (w.get("steps") if isinstance(w.get("steps"), list) else [])
        if isinstance(s, dict) and isinstance(s.get("from"), str)
    }
    wanted |= {
        s.get("to")
        for w in ways
        for s in (w.get("steps") if isinstance(w.get("steps"), list) else [])[:1]
        if isinstance(s, dict) and s.get("from") == PERSON and isinstance(s.get("to"), str)
    }
    bodies = _bodies(read, wanted & set(names))
    out = []
    for way in ways:
        title = _text(way.get("title"), _LIMITS["title_chars"])
        steps = way.get("steps") if isinstance(way.get("steps"), list) else []
        good = []
        lost = 0
        for number, step in enumerate(steps[: _LIMITS["steps"]]):
            if not isinstance(step, dict):
                continue
            a, b, text = step.get("from"), step.get("to"), _text(step.get("text"), _LIMITS["title_chars"])
            if not (isinstance(a, str) and isinstance(b, str)):
                found = False
            elif a == PERSON:
                # A person starts a way, and only what a person can start.
                found = number == 0 and any(startable(*body, _called(b)) for body in bodies.get(b, []))
            else:
                found = any(calls(*body, _called(b)) for body in bodies.get(a, []))
            if text and found and b in names:
                good.append({"from": a, "to": b, "text": text})
            else:
                lost += 1
        if title and len(good) > 1:
            out.append({"title": title, "steps": good, "left_out": lost})
        else:
            dropped.append("a way: fewer than two of its steps could be found in the code")
    return out


def _parts(value: object, read, names: dict, dropped: list) -> dict[str, dict]:
    """Each part's name and line, by its number."""
    out: dict[str, dict] = {}
    for entry in value if isinstance(value, list) else []:
        n = entry.get("part") if isinstance(entry, dict) else None
        if type(n) is not int or not 1 <= n <= len(read.parts):
            dropped.append("a part that does not exist")
            continue
        name = _text(entry.get("name"), _LIMITS["name_chars"])
        does = _text(entry.get("does"), _LIMITS["sentence_chars"])
        if name and does:
            out[str(n)] = {
                "name": name,
                "does": does,
                "in": _text(entry.get("in"), _LIMITS["title_chars"]),
                "out": _text(entry.get("out"), _LIMITS["title_chars"]),
            }
    return out


def take(read, answer: str) -> dict:
    """Keep what holds of an answer; the result says what was kept and what was left out."""
    start = answer.find("{")
    try:
        data = json.JSONDecoder().raw_decode(answer[start:])[0] if start >= 0 else None
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict):
        return {"kept": False, "left_out": ["the answer holds no JSON object"]}
    names = _names(read)
    dropped: list[str] = []
    record = {
        key: _claims(data.get(key), read, names, dropped, key) for key in ("purpose", "who", "together")
    }
    record["parts"] = _parts(data.get("parts"), read, names, dropped)
    record["ways"] = _ways(data.get("ways"), read, names, dropped)
    if not record["purpose"]:
        return {"kept": False, "left_out": dropped or ["no sentence says what the program is for"]}
    read.store.write("front", "page", {"basis": basis(read), **record})
    return {"kept": True, "left_out": dropped, "ways": len(record["ways"]), "parts": len(record["parts"])}
