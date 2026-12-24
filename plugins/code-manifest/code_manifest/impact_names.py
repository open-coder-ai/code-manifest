"""The functions of a Python source text."""

from __future__ import annotations

import ast

from .pyparse import parse


def parse_functions(text: str, file: str) -> list[dict]:
    """Every function and method in a source text: qualified name, file and line span."""
    try:
        tree = parse(text)
    except SyntaxError:
        return []
    out: list[dict] = []
    _walk(tree.body, "", file, out)
    return out


def exclusive(text: str, one: int, other: int) -> bool:
    """True when two lines stand in different branches of one if, so no run passes both."""
    try:
        tree = parse(text)
    except SyntaxError:
        return False

    def inside(body: list, line: int) -> bool:
        return any(node.lineno <= line <= node.end_lineno for node in body)

    return any(
        (inside(n.body, one) and inside(n.orelse, other)) or (inside(n.orelse, one) and inside(n.body, other))
        for n in ast.walk(tree)
        if isinstance(n, ast.If)
    )


def _walk(body: list, prefix: str, file: str, out: list[dict]) -> None:
    """Add the defs of a body and of the classes and functions inside it."""
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = prefix + node.name
            # A function's span starts at its first decorator, so a citation may cover the decorators too.
            start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            out.append({"name": name, "file": file, "line": start, "end": node.end_lineno})
            _walk(node.body, name + ".", file, out)
        elif isinstance(node, ast.ClassDef):
            _walk(node.body, prefix + node.name + ".", file, out)
