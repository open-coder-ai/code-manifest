"""The other outcomes of each Python function, counted by the syntax tree and never by a model.

Other languages are not counted: the product has no patterns that see these for sure.
"""

from __future__ import annotations

import ast

_DEFINES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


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
