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
# A space before a closing quote or bracket is not a place to break a line.
_BREAK = re.compile(r"\s+(?![”’)\]\s])")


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


def _width(text: str, bold: bool = False) -> float:
    """An upper estimate of a text's width in Arial at FONT, in picture units."""
    total = 0.0
    for c in text:
        if c in "il.,:;'|!jI ()[]/ft\"-":
            total += 0.36
        elif c in "mwMW@%_—" or unicodedata.east_asian_width(c) in "WF":
            total += 1.02
        elif c.isupper() or c.isdigit() or c in "“”+=<>~&#$?":
            total += 0.7
        else:
            total += 0.57
    return total * FONT * (1.08 if bold else 1.0)


def wrap(words: list[tuple[str, bool]], limit: float) -> list[list[tuple[str, bool]]]:
    """Lines of (text, bold) runs no wider than limit; a word too long for a line is cut."""
    lines: list[list[tuple[str, bool]]] = [[]]
    used = 0.0
    for word, bold in words:
        gap = _width(" ") if lines[-1] else 0.0
        if lines[-1] and used + gap + _width(word, bold) > limit:
            lines.append([])
            used = gap = 0.0
        while _width(word, bold) > limit and len(word) > 1:
            cut = len(word) - 1
            while cut > 1 and _width(word[:cut], bold) > limit:
                cut -= 1
            lines[-1].append((word[:cut], bold))
            lines.append([])
            word, used = word[cut:], 0.0
        text = (" " if lines[-1] else "") + word
        if lines[-1] and lines[-1][-1][1] == bold:
            lines[-1][-1] = (lines[-1][-1][0] + text, bold)
        else:
            lines[-1].append((text, bold))
        used += gap + _width(word, bold)
    return [line for line in lines if line]


def step_words(step: dict, mark: str) -> list[tuple[str, bool]]:
    """The words of an arrow's label: the mark in bold, the condition, then what happens."""
    lead = [(mark + ":", True)] if mark else []
    when = f"when {step['when']}: " if step.get("when") else ""
    return lead + [(word, False) for word in _BREAK.split((when + step["text"]).strip())]


def layout(steps: list[dict], step_marks: list[str], lanes: list[str]) -> dict:
    """Where the lane heads, label boxes, lines and arrows of one picture sit."""
    used = {name for s in steps for name in (s["from"], s["to"])}
    lanes = [name for name in lanes if name in used]
    gap = WIDTH / len(lanes)
    x = {name: round(gap * (i + 0.5), 1) for i, name in enumerate(lanes)}
    head_width = round(min(gap - 10, 150), 1)
    names = {name: wrap([(name, True)], head_width - 12) for name in lanes}
    head_height = max(len(n) for n in names.values()) * LINE + 18
    heads = [{"x": x[n], "width": head_width, "height": head_height, "lines": names[n]} for n in lanes]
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
