"""Python source of a repository, looked at before it is parsed.

Before Python 3.11 a very long chain of operators ends the whole program inside ast.parse, so it is not asked there. The
same limit holds on every version, so that every system puts a file in the same list.
"""

from __future__ import annotations

import ast
import io
import json
import tokenize
from functools import lru_cache
from pathlib import Path

_LIMIT = json.loads((Path(__file__).parent / "data" / "whole.json").read_text(encoding="utf-8"))["limits"][
    "chain"
]

# Each of these makes the tree one level deeper when it follows another in one expression.
_LINKS = frozenset(["+", "-", "*", "/", "//", "%", "|", "&", "^", "<<", ">>", "@", "."])


def parse(text: str, mode: str = "exec") -> ast.AST:
    """ast.parse, with SyntaxError for every text that is not read; nothing else parses a repository's text."""
    if too_chained(text):
        raise SyntaxError("it chains too many operators to be read")
    try:
        return ast.parse(text, mode=mode)
    except (ValueError, RecursionError, MemoryError) as exc:  # what the parser raises for what it cannot hold
        raise SyntaxError("it cannot be read as python") from exc


@lru_cache(maxsize=32)
def too_chained(text: str) -> bool:
    """True when one expression chains more operators, attributes, calls or subscripts than the limit."""
    if _marks(text) <= _LIMIT:
        return False
    open_ = [[0, 0]]  # per bracket: (links of the running element, most of an earlier one)
    before = ""
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            word = token.string
            # Before 3.12 an f-string is one token: what its fields chain is not seen, so its marks count.
            if token.type == tokenize.STRING and _fields(word) and _marks(word) > _LIMIT:
                return True
            if token.type == tokenize.NEWLINE:
                open_ = [[0, 0]]
            elif token.type == tokenize.OP:
                if word in _LINKS or (word in "([" and before):
                    open_[-1][0] += 1
                if word in "([{":
                    open_.append([0, 0])
                elif word in ")]}" and len(open_) > 1:
                    open_[-2][0] += max(open_.pop())
                elif word in (",", ":", ";", "="):
                    open_[-1] = [0, max(open_[-1])]
                if open_[-1][0] > _LIMIT:
                    return True
            if token.type not in (tokenize.NL, tokenize.COMMENT):
                # A bracket after a name, a string or a closed bracket is a call or a subscript.
                ends = token.type in (tokenize.NAME, tokenize.STRING) or word in (")", "]", "}")
                before = word if ends else ""
    except (tokenize.TokenError, SyntaxError, ValueError):
        return True
    return False


def _marks(text: str) -> int:
    """How many characters of a text could make a link."""
    return sum(map(text.count, ".+-*/%|&^@<>(["))


def _fields(literal: str) -> bool:
    """True for an f-string literal with something to evaluate."""
    prefix = literal[: len(literal) - len(literal.lstrip("rRbBuUfF"))]
    return "f" in prefix.lower() and "{" in literal.replace("{{", "")
