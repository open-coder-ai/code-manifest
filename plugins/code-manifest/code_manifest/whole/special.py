"""The other outcomes of each function, counted by the program and never by a model.

Python by the syntax tree; a language with braces by its words outside strings and comments.
"""

from __future__ import annotations

import ast
import re

_DEFINES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_WORD = re.compile(r"[{}]|(?<![.\w$])(return|throw|catch|continue|break|switch|for|while|do)(?![\w$])")
_PANIC = re.compile(_WORD.pattern + r"|(?<![.\w$])(panic)(?=\()")
_KINDS = {"throw": "raise", "panic": "raise", "catch": "except", "continue": "skip", "break": "skip"}


def _usual(body: list) -> ast.Return | None:
    """The return a function reaches when nothing special happens; None when it ends without one."""
    while body:
        last = body[-1]
        if isinstance(last, ast.Return):
            return last
        if isinstance(last, ast.If):
            body = last.orelse
        elif isinstance(last, (ast.With, ast.AsyncWith, ast.Try)):
            body = last.body
        else:
            break
    return None


def _kinds(node: ast.AST) -> list[tuple[int, str]]:
    """(line, kind) of what one node adds beside the usual result."""
    if isinstance(node, ast.Return):
        return [(node.lineno, "early return")]
    if isinstance(node, ast.Raise):
        return [(node.lineno, "raise")]
    if isinstance(node, ast.Assert):
        return [(node.lineno, "assert")]
    if isinstance(node, ast.ExceptHandler):
        return [(node.lineno, "except")]
    if isinstance(node, (ast.Continue, ast.Break)):
        return [(node.lineno, "skip")]
    if isinstance(node, ast.IfExp):
        return [(node.lineno, "either-or")]
    if isinstance(node, ast.comprehension):
        return [(test.lineno, "skip") for test in node.ifs]
    return []


def _own(function: ast.AST) -> list[tuple[int, str]]:
    """The other outcomes in a function's own body; a function or class inside it counts its own."""
    usual = _usual(function.body)
    found = []
    pending = list(function.body)
    while pending:
        node = pending.pop()
        if isinstance(node, _DEFINES):
            continue
        if node is not usual:
            found += _kinds(node)
        pending += ast.iter_child_nodes(node)
    return sorted(found)


def special_cases(text: str) -> dict[tuple[int, int], list[tuple[int, str]]] | None:
    """By (first line, last line) of each function, its other outcomes; None when the text cannot be read."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    return {
        (min([n.lineno, *(d.lineno for d in n.decorator_list)]), n.end_lineno): _own(n)
        for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _last_statement(before: str, above: str) -> bool:
    """True when a return with this text before it on its line, and this line above, stands by itself."""
    if before:
        return before.endswith(("{", ";"))
    return not above.endswith((")", "else"))


def _braced_own(lines: list[str], numbers: list[int], language: str) -> list[tuple[int, str]]:
    """The other outcomes on these lines of one function.

    The usual return is the last one that stands by itself directly in the body; when in doubt a return
    counts as early. A break that only leaves a switch is not counted.
    """
    words = _PANIC if language == "go" else _WORD
    found: list[tuple[int, str]] = []
    usual = None
    blocks: list[str | None] = []  # what opened each brace: switch, a loop, or nothing of these
    opener = None
    above = ""
    for n in numbers:
        line = lines[n - 1]
        for match in words.finditer(line):
            if match[0] == "{":
                blocks.append(opener)
                opener = None
            elif match[0] == "}":
                if blocks:
                    blocks.pop()
            elif match[0] in ("switch", "for", "while", "do"):
                opener = match[0]
            elif match[0] == "return":
                if len(blocks) == 1 and _last_statement(line[: match.start()].strip(), above):
                    usual = len(found)
                found.append((n, "early return"))
            elif match[0] != "break" or next((b for b in reversed(blocks) if b), None) != "switch":
                found.append((n, _KINDS[match[0]]))
        above = line.strip() or above
    if usual is not None:
        del found[usual]
    return found


def braced_cases(code: str, language: str, functions: list) -> dict[tuple[int, int], list[tuple[int, str]]]:
    """By (first line, last line) of each function, its other outcomes; a function inside it counts its own."""
    lines = code.split("\n")
    out = {}
    for fn in functions:
        holes = dict(fn.holes)
        numbers = []
        n = fn.line
        while n <= fn.end:
            if n in holes:
                n = holes[n] + 1
                continue
            numbers.append(n)
            n += 1
        out[fn.line, fn.end] = _braced_own(lines, numbers, language)
    return out
