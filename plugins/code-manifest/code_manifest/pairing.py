"""Which old and new lines of code are one thing: conditions rewritten, and code that is still there."""

from __future__ import annotations

import json
import re
from pathlib import Path

_DATA = json.loads((Path(__file__).parent / "data" / "pairing.json").read_text(encoding="utf-8"))
_TOKEN = re.compile(_DATA["token"])
_NAME = re.compile(r"[^\W\d]\w*\Z")
_NUMBER = re.compile(r"\d[\w.]*\Z")
_WORDS = set(_DATA["not_names"])
_LEADING = set(_DATA["leading"])
_JOINS = set(_DATA["joins"])
_COMPARES = set(_DATA["compares"])
_NOTS = {"not", "!"}
_OPEN, _CLOSE = {"(", "[", "{"}, {")", "]", "}"}


def tokens(text: str) -> list[str]:
    """The text as code words and marks, so that white space makes no difference."""
    return _TOKEN.findall(text)


def _names(part: list[str]) -> set[str]:
    return {t for t in part if _NAME.match(t) and t not in _WORDS}


def expression(condition: str) -> list[str]:
    """A quoted condition without the keyword before it and the colon or brace after it."""
    found = tokens(condition)
    while found and found[0] in _LEADING:
        found = found[1:]
    while found and found[-1] in (":", "{", "then", "do"):
        found = found[:-1]
    return found


def test_of(condition: str) -> tuple[str, ...]:
    """The test a quoted condition makes: without "else value", as a one-line choice writes it."""
    part = expression(condition)
    depths = _depths(part)
    cut = next((i for i, t in enumerate(part) if t == "else" and not depths[i]), len(part))
    return tuple(part[:cut])


def _depths(part: list[str]) -> list[int]:
    """Each token's depth in brackets."""
    depth, out = 0, []
    for t in part:
        depth -= t in _CLOSE
        out.append(depth)
        depth += t in _OPEN
    return out


def _unwrap(part: list[str]) -> list[str]:
    """The part without brackets that hold all of it."""
    while len(part) > 1 and part[0] == "(" and part[-1] == ")" and min(_depths(part)[1:-1], default=1) > 0:
        part = part[1:-1]
    return part


def clauses(part: list[str]) -> list[tuple[str, ...]]:
    """The checks an expression joins with and, or; of a choice ("a ? b : c"), the checks of a."""
    part = _unwrap(part)
    depths = _depths(part)
    if choice := [i for i, t in enumerate(part) if t == "?" and depths[i] == 0]:
        part = part[: choice[0]]
        depths = depths[: choice[0]]
    cuts = [i for i, t in enumerate(part) if t in _JOINS and depths[i] == 0]
    if not cuts:
        part = _unwrap(part)
        return (
            clauses(part)
            if any(t in _JOINS for t, d in zip(part, _depths(part), strict=True) if not d)
            else [tuple(part)]
        )
    out = []
    for lo, hi in zip([-1, *cuts], [*cuts, len(part)], strict=True):
        out += clauses(part[lo + 1 : hi])
    return out


def _bare(clause: tuple) -> list[str]:
    """A check without a "not" in front of it."""
    part = _unwrap(list(clause))
    while part and part[0] in _NOTS:
        part = _unwrap(part[1:])
    return part


def _split(part: list[str]) -> tuple[list[str], str, list[str]]:
    """(left, comparison, right) of a check; the comparison is empty when it has none."""
    depths = _depths(part)
    for i, t in enumerate(part):
        if depths[i] == 0 and t in _COMPARES:
            end = i + 1
            while end < len(part) and part[end] in ("not", "in"):
                end += 1
            return part[:i], " ".join(part[i:end]), part[end:]
    return part, "", []


def _extends(old: list[str], new: list[str]) -> bool:
    """True when new is old with more inside it: a wrapper or an owner added, the same last name kept."""
    old_names = [t for t in old if _NAME.match(t) and t not in _WORDS]
    new_names = [t for t in new if _NAME.match(t) and t not in _WORDS]
    if not old_names or not new_names or old_names[-1] != new_names[-1]:
        return False
    rest = iter(new)
    return all(t in rest for t in old)


def _called(old: list[str], new: list[str]) -> bool:
    """True when new is old with one call of no argument on it, as name.lower() is of name."""
    return len(new) == len(old) + 4 and new[: len(old)] == old and new[-4::2] == [".", "("] and new[-1] == ")"


def _same_check(a: tuple, b: tuple) -> bool:
    """True when two checks are one check written again: negated, its bound moved, or its value wrapped."""
    old, new = _bare(a), _bare(b)
    if not _names(old) or not _names(new):
        return False
    if old == new:
        return True
    (left, op, right), (left2, op2, right2) = _split(old), _split(new)
    if op and op2:
        if left == left2 and right == right2:
            return True
        if op == op2 and left == left2:
            return all(_NUMBER.match(t) for t in (*right, *right2))
        same = right == right2 and op == op2
        return same and any(_extends(a, b) or _called(a, b) for a, b in ((left, left2), (left2, left)))
    return not op and not op2 and (_extends(old, new) or _extends(new, old))


def rewritten(old: str, new: str) -> bool:
    """True when a gone condition and a new one are one condition, narrowed, widened or written again."""
    a, b = clauses(expression(old)), clauses(expression(new))
    small, large = (a, b) if len(a) <= len(b) else (b, a)
    if not any(_names(list(c)) for c in small):
        return False
    have = [tuple(_unwrap(list(c))) for c in large]
    if all(tuple(_unwrap(list(c))) in have for c in small):
        return True
    shared = sum(1 for c in small if tuple(_unwrap(list(c))) in have)
    if shared >= 2 and 3 * shared >= 2 * len(large):
        return True
    return all(any(_same_check(c, d) for d in large) for c in small) and len(small) == len(large)


def _holds(new: dict, old: dict) -> bool:
    """True when the new condition has the old one's words inside it."""
    part = expression(old.get("condition") or "")
    return bool(places([expression(new.get("condition") or "")], part))


def _one_change(old: dict, new: dict) -> bool:
    """True when the two may be one row.

    A condition the other version also holds was not rewritten, unless it is a part of the other one and the
    diff touched it: then the check gained or lost a part.
    """
    for one, other in ((old, new), (new, old)):
        kept = one.get("replaced") is False or old.get("replaced") is False
        if "found" in one and (not _holds(other, one) or kept):
            return False
    was, now = old.get("condition") or "", new.get("condition") or ""
    return rewritten(was, now) or rewritten(was, _expanded(now, new.get("aliases") or {}, was))


def plain(condition: str) -> str:
    """A quoted condition without the keyword before it, the colon or brace after it and outer brackets."""
    text = _KEYWORD.sub("", " ".join(condition.split()))
    text = re.sub(r"(?:\s*[:{]|\s+(?:then|do))$", "", text)
    if text.startswith("(") and text.endswith(")") and _unwrap(tokens(text)) != tokens(text):
        return text[1:-1]
    return text


def also_needs(old: str, new: str) -> str | None:
    """What the new condition asks for on top of the old one, when it is the old one and more, joined by and."""
    was, now = plain(old), plain(new)
    for found in _AND.finditer(now):
        left, right = now[: found.start()], now[found.end() :]
        for same, more in ((left, right), (right, left)):
            if tokens(same) == tokens(was) and not any(t in ("or", "||") for t in tokens(more)):
                return more
    return None


def pair_conditions(gone: list[dict], new: list[dict]) -> tuple[list[tuple], list, list]:
    """(rows, only gone, only new); a row is (gone conditions, new conditions) that are one change.

    Each gone condition takes the first free new one; one left over joins a row that absorbed or split it.
    """
    rows: list[tuple[list, list]] = []
    taken: set[int] = set()
    left = []
    for d in gone:
        match = next((n for n in new if id(n) not in taken and _one_change(d, n)), None)
        if match is None:
            left.append(d)
        else:
            taken.add(id(match))
            rows.append(([d], [match]))
    only_gone = []
    for d in left:
        row = next((r for r in rows if _one_change(d, r[1][0])), None)
        row[0].append(d) if row else only_gone.append(d)
    only_new = []
    for n in (n for n in new if id(n) not in taken):
        row = next((r for r in rows if _one_change(r[0][0], n)), None)
        row[1].append(n) if row else only_new.append(n)
    return rows, only_gone, only_new


class Lines(list):
    """Lines of tokens that keep, from the first search on, where each token stands.

    Not to be changed in place after that.
    """

    stands: tuple | None = None


def code_lines(text: str, loose: bool = False) -> list[list[str]]:
    """Each line's tokens, without what ends it; a line that is only a comment has none.

    A comma or semicolon at a line's end makes no difference. Loose drops closing brackets there too, for
    whole lines compared with whole lines; a condition is looked for with its own brackets.
    """
    ends = {",", ";"} | (_CLOSE if loose else set())
    marks = tuple(_DATA["comment_starts"])
    found = Lines([] if line.lstrip().startswith(marks) else tokens(line) for line in text.splitlines())
    for line in found:
        while line and line[-1] in ends:
            line.pop()
    return found


def places(lines: list[list[str]], part: list[str]) -> list[int]:
    """The line (from 1) of each place the tokens of part stand, whatever the white space and line breaks."""
    if not part:
        return []
    words, numbers, where = getattr(lines, "stands", None) or _stands(lines)
    size = len(part)
    return [numbers[i] for i in where.get(part[0], ()) if words[i : i + size] == part]


def _stands(lines: list[list[str]]) -> tuple[list[str], list[int], dict[str, list[int]]]:
    """Every token in order, the line of each, and where each word stands; kept on Lines."""
    words: list[str] = []
    numbers: list[int] = []
    for n, line in enumerate(lines, 1):
        words += line
        numbers += [n] * len(line)
    where: dict[str, list[int]] = {}
    for i, t in enumerate(words):
        where.setdefault(t, []).append(i)
    if isinstance(lines, Lines):
        lines.stands = words, numbers, where
    return words, numbers, where


def still_at(part: list[str], there: list[list[str]], here: list[list[str]]) -> int | None:
    """Where the other version of the file holds part, when it holds it as often as this one or more."""
    if not _names(part) and len(part) < 3:
        return None
    count = len(places(here, part))
    found = places(there, part)
    return found[0] if count and len(found) >= count else None


def substantial(part: list[str]) -> bool:
    """True when code is long enough that finding it elsewhere says it is the same code."""
    return len(part) >= _DATA["moved_tokens"] and len(_names(part)) >= 2


_KEYWORD = re.compile(r"^(?:}\s*)?(?:else if|if|elif|while|unless|when|case|guard)(?:\s+|(?=\())")
_AND = re.compile(r"\s*(?:&&|\band\b)\s*")
_ALIAS = re.compile(_DATA["alias"])


def local_names(condition: str, before: list[str]) -> dict[str, str]:
    """The local names a condition uses, each with the call whose result it was given on a line before."""
    values = {}
    for line in before:
        if found := _ALIAS.match(line):
            values[found[1]] = found[2]
    part = tokens(condition)
    return {t: values[t] for i, t in enumerate(part) if t in values and part[i - 1 : i] != ["."]}


def _expanded(condition: str, names: dict[str, str], unless: str) -> str:
    """The condition with the local names the other condition does not use put back to their values."""
    other = set(tokens(unless))
    part = tokens(condition)
    out = [
        names[t] if t in names and t not in other and part[i - 1 : i] != ["."] else t
        for i, t in enumerate(part)
    ]
    return " ".join(out)
