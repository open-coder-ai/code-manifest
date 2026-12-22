"""The before and after flow: which steps differ, and where each part of a picture sits."""

from __future__ import annotations

import json
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

_FLOW = json.loads((Path(__file__).parent / "data" / "flow.json").read_text(encoding="utf-8"))

WIDTH = 640
FONT = 15
LINE = 20
RADIUS = 11
_PAD = RADIUS + 1
# A lane name is drawn smaller before any part of it is cut.
_SIZES = (FONT, 13, 12, 11)
_ADVANCE = json.loads((Path(__file__).parent / "data" / "text_widths.json").read_text(encoding="utf-8"))
# Room for a fallback font a little wider than Arial.
_SLACK = 1.04
# Where an identifier may break: camelCase, "_", "." and "::".
_PARTS = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[_.])(?=[^_.])|(?<=::)")
# A space before a closing quote or bracket is not a place to break a line.
_BREAK = re.compile(r"\s+(?![”’)\]\s])")
# A closed pair of backticks on one line.
BACKTICKED = re.compile(r"`([^`\n]+)`")
_LEADING_WHEN = re.compile(r"^\s*when\b[\s,:]*", re.IGNORECASE)


def plain_when(text: str) -> str:
    """A step's when without a leading "when": the page writes that word itself."""
    while (cut := _LEADING_WHEN.sub("", text, count=1)) != text:
        text = cut
    return text


def without_whens(flow: object) -> object:
    """A copy of a flow with each step's leading "when" dropped; anything badly shaped stays as it is."""
    if not isinstance(flow, dict):
        return flow
    out = dict(flow)
    for side in ("before", "after"):
        if not isinstance(flow.get(side), list):
            continue
        out[side] = steps = []
        for step in flow[side]:
            if isinstance(step, dict) and isinstance(step.get("when"), str):
                when = plain_when(step["when"])
                step = {k: v for k, v in step.items() if k != "when"} | ({"when": when} if when else {})
            steps.append(step)
    return out


def _opcodes(a: list, b: list) -> list:
    return SequenceMatcher(None, a, b, autojunk=False).get_opcodes()


def marks(before: list[dict], after: list[dict]) -> tuple[list[str], list[str]]:
    """A mark per step: "" unchanged, "Changes"/"Changed", or "Gone"/"New".

    Identical steps are lined up first, so a repeated (from, to) pair cannot shift them; the gaps between
    them are then lined up on (from, to).
    """
    old = ["Gone"] * len(before)
    new = ["New"] * len(after)

    def full(step: dict) -> tuple:
        return step["from"], step["to"], step["text"], step.get("when") or ""

    for tag, i1, i2, j1, j2 in _opcodes([full(s) for s in before], [full(s) for s in after]):
        if tag == "equal":
            old[i1:i2] = [""] * (i2 - i1)
            new[j1:j2] = [""] * (j2 - j1)
            continue
        pairs = [(s["from"], s["to"]) for s in before[i1:i2]], [(s["from"], s["to"]) for s in after[j1:j2]]
        for inner, a1, a2, b1, _ in _opcodes(*pairs):
            if inner == "equal":
                for k in range(a2 - a1):
                    old[i1 + a1 + k] = "Changes"
                    new[j1 + b1 + k] = "Changed"
    return old, new


def lane_order(before: list[dict], after: list[dict]) -> list[str]:
    """Lanes left to right: Caller, then functions as they first appear, then the other outside lanes."""
    names = dict.fromkeys(name for s in (*before, *after) for name in (s["from"], s["to"]))
    outside = _FLOW["outside_lanes"]

    def rank(name: str) -> int:
        return 0 if name == _FLOW["first_lane"] else 2 if name in outside else 1

    return sorted(names, key=rank)


def _width(text: str, bold: bool = False, size: int = FONT) -> float:
    """A text's width in picture units, from Arial's measured advances."""
    table = _ADVANCE["bold" if bold else "regular"]
    total = sum(table.get(c, 1000 if unicodedata.east_asian_width(c) in "WF" else 667) for c in text)
    return total * size / 1000 * _SLACK


def _pieces(word: str, bold: bool, limit: float, size: int) -> list[str]:
    """A word as it may be broken: whole, else at its parts, else cut."""
    if _width(word, bold, size) <= limit:
        return [word]
    pieces = []
    for part in filter(None, _PARTS.split(word)):
        while _width(part, bold, size) > limit and len(part) > 1:
            cut = len(part) - 1
            while cut > 1 and _width(part[:cut], bold, size) > limit:
                cut -= 1
            pieces.append(part[:cut])
            part = part[cut:]
        pieces.append(part)
    return pieces


def wrap(words: list[tuple[str, bool]], limit: float, size: int = FONT) -> list[list[tuple[str, bool]]]:
    """Lines of (text, bold) runs no wider than limit."""
    lines: list[list[tuple[str, bool]]] = [[]]
    used = 0.0
    for word, bold in words:
        for n, piece in enumerate(_pieces(word, bold, limit, size)):
            space = " " if n == 0 and lines[-1] else ""
            if lines[-1] and used + _width(space + piece, bold, size) > limit:
                lines.append([])
                space, used = "", 0.0
            text = space + piece
            used += _width(text, bold, size)
            if lines[-1] and lines[-1][-1][1] == bold:
                lines[-1][-1] = (lines[-1][-1][0] + text, bold)
            else:
                lines[-1].append((text, bold))
    return [line for line in lines if line]


def head_lines(name: str, limit: float) -> tuple[int, list[list[tuple[str, bool]]]]:
    """(size, lines) of a lane name: the largest size at which no part of it has to be cut."""
    for size in _SIZES:
        if all(_width(part, True, size) <= limit for part in _PARTS.split(name) for part in part.split()):
            break
    return size, wrap([(word, True) for word in name.split()], limit, size)


def step_words(step: dict, mark: str) -> list[tuple[str, bool]]:
    """The words of an arrow's label: the mark in bold, the condition, then what happens."""
    lead = [(word, True) for word in (mark + ":").split()] if mark else []
    when = f"when {step['when']}: " if step.get("when") else ""
    words = BACKTICKED.sub(r"\1", when + step["text"])
    return lead + [(word, False) for word in _BREAK.split(words.strip())]


def layout(steps: list[dict], step_marks: list[str], lanes: list[str]) -> dict:
    """Where the lane heads, label boxes, lines and arrows of one picture sit.

    lanes holds both sides' lanes, so a lane keeps its place; only those this side uses are drawn.
    """
    used = {name for s in steps for name in (s["from"], s["to"])}
    gap = WIDTH / len(lanes)
    x = {name: round(gap * (i + 0.5), 1) for i, name in enumerate(lanes)}
    head_width = round(min(gap - 10, 150), 1)
    # Every lane sets the head height, so both pictures share it.
    names = {name: head_lines(name, head_width - 10) for name in lanes}
    head_height = max(len(lines) for _, lines in names.values()) * LINE + 18
    heads = [
        {"x": x[n], "width": head_width, "height": head_height, "size": names[n][0], "lines": names[n][1]}
        for n in lanes
        if n in used
    ]
    top = head_height + 14
    boxes = []
    for number, (step, mark) in enumerate(zip(steps, step_marks, strict=True), 1):
        start, end = x[step["from"]], x[step["to"]]
        left, width = min(start, end) - _PAD, abs(end - start) + 2 * _PAD
        lines = wrap(step_words(step, mark), width - 16)
        arrow = top + len(lines) * LINE + 18
        height = arrow - top + RADIUS + 4
        boxes.append(
            {
                "number": number,
                "mark": mark,
                "x": round(left, 1),
                "y": top,
                "width": round(width, 1),
                "height": height,
                "lines": lines,
                "from": start,
                "to": end,
                "arrow": arrow,
                "back": step["to"] == _FLOW["first_lane"],
            }
        )
        top += height + 8
    return {"height": top + 6, "heads": heads, "steps": boxes}
