"""How long a chain of operators Python source holds.

Before Python 3.11 a very long one ends the whole program inside ast.parse, so it is not asked there. The
same limit holds on every version, so that every system puts a file in the same list.
"""

from __future__ import annotations

import io
import tokenize

from .settings import RULES

# Each of these makes the tree one level deeper when it follows another in one expression.
_LINKS = frozenset(["+", "-", "*", "/", "//", "%", "|", "&", "^", "<<", ">>", "@", "."])


def too_chained(text: str) -> bool:
    """True when one expression chains more operators, attributes, calls or subscripts than the limit."""
    limit = RULES["limits"]["chain"]
    if sum(map(text.count, ".+-*/%|&^@<>([")) <= limit:
        return False
    open_ = [[0, 0]]  # per bracket: (links of the running element, most of an earlier one)
    before = ""
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            word = token.string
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
                if open_[-1][0] > limit:
                    return True
            if token.type not in (tokenize.NL, tokenize.COMMENT):
                # A bracket after a name, a string or a closed bracket is a call or a subscript.
                ends = token.type in (tokenize.NAME, tokenize.STRING) or word in (")", "]", "}")
                before = word if ends else ""
    except (tokenize.TokenError, SyntaxError, ValueError):
        return True
    return False
