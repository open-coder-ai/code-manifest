"""Whether the lines of one function call another: the name called, or handed on to be called.

An assignment, a negation, a field that is read, a comment and a string are no call, although they hold
the name. A language with braces is read with its comments and strings blanked, Python by its syntax tree.
"""

from __future__ import annotations

import ast
import re

from ..blanking import blank
from ..pyparse import parse

# Where a bare name is a value that can be called, so that naming it as an argument hands it on.
_HANDS_ON = frozenset(("javascript", "typescript", "go", "rust", "csharp"))
_BLANKED = frozenset(("go", "java", "csharp", "javascript", "typescript", "rust", "kotlin", "php", "shell"))
# Words that define a name, and words before a bracket that call nothing.
_DEFINING = r"(?<!\bfunction )(?<!\bfunc )(?<!\bfn )(?<!\bdef )(?<!\bfun )"
_NOT_CALLERS = frozenset(("if", "while", "for", "switch", "return", "catch", "elif", "and", "or", "not"))
# Type arguments between a name and its bracket, one level of them inside another.
_TYPES = r"(?:\s*(?:::)?<[^<>(){};=]*(?:<[^<>(){};=]*>[^<>(){};=]*)*>)?"


def _python(text: str, first: int, last: int, name: str) -> bool:
    try:
        tree = parse(text)
    except SyntaxError:
        return False
    inside = [n for n in ast.walk(tree) if first <= getattr(n, "lineno", 0) <= last]
    bound = {n.id for n in inside if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    bound |= {n.arg for n in inside if isinstance(n, ast.arg)}

    def is_it(node: ast.expr, handed: bool) -> bool:
        if isinstance(node, ast.Attribute):
            return node.attr == name
        return isinstance(node, ast.Name) and node.id == name and not (handed and name in bound)

    for node in inside:
        if isinstance(node, ast.Call):
            given = [*node.args, *(k.value for k in node.keywords)]
            # A field read is not handed on as a function: only a bare name or a method of the object.
            own = [
                g
                for g in given
                if not isinstance(g, ast.Attribute) or getattr(g.value, "id", "") in ("self", "cls")
            ]
            if is_it(node.func, False) or any(is_it(g, True) for g in own):
                return True
        elif isinstance(node, (ast.Dict, ast.List, ast.Tuple)):
            # A table of functions hands each one on to whoever takes it from there.
            held = node.values if isinstance(node, ast.Dict) else node.elts
            if isinstance(getattr(node, "ctx", None), ast.Store):
                continue
            if any(isinstance(h, ast.Name) and is_it(h, True) for h in held):
                return True
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if any(is_it(d, False) for d in node.decorator_list):
                return True
    return False


def _braced(lines: list[str], language: str, name: str) -> bool:
    code = "\n".join(lines)
    word = rf"(?<![\w$]){re.escape(name)}(?![\w$])"
    if language == "shell":
        return bool(
            re.search(
                rf"(?:^|[;&|({{!]|\$\(|\b(?:then|do|else|if|while|trap)\s)[ \t]*{word}(?!-|[ \t]*[=(])",
                code,
                re.MULTILINE,
            )
        )
    if re.search(_DEFINING + word + _TYPES + r"\s*\(", code):
        return True
    # Kotlin writes a call whose only argument is a block without brackets.
    if language == "kotlin" and re.search(_DEFINING + r"(?<!\bclass )(?<!\bobject )" + word + r"\s*\{", code):
        return True
    if re.search(rf"::\s*{re.escape(name)}(?![\w$])", code):
        return True
    if language not in _HANDS_ON or re.search(rf"(?<![\w$.]){re.escape(name)}\s*(?::=|=(?![=>]))", code):
        return False  # a name given a value here is a variable, whatever else is called so
    table = rf"[{{,]\s*(?:[\w$]+|_)\s*:\s*{re.escape(name)}\s*(?=[,}}])"
    if language == "javascript" and re.search(table, code):
        return True
    handed = re.finditer(rf"[(,]\s*(?:(?:this|self|[A-Z]\w*)\.|&)?{re.escape(name)}\s*(?=[,)])", code)
    for found in handed:
        before = re.search(r"([\w$]*)\s*$", code[: found.start()])
        if found[0].startswith(",") or (before and before[1] and before[1] not in _NOT_CALLERS):
            return True
    return False


def _body(code: str) -> str:
    """A function's text without its own header, which holds its own name."""
    depth = 0
    for at, char in enumerate(code):
        depth += (char == "(") - (char == ")")
        if char == "{" and depth <= 0:
            return code[at:]
    # No braces: what follows the first "=>" or "=" outside the brackets, else the lines after the first.
    depth = 0
    for at, char in enumerate(code):
        depth += (char == "(") - (char == ")")
        if char == "=" and depth <= 0:
            return code[at + 1 :].removeprefix(">")
    return code.partition("\n")[2]


# Words above or before a function that make it one a person can start: a command or a page's handler.
_HANDLER = re.compile(r"command|group|route|callback|^(?:get|post|put|patch|delete)$|Mapping$", re.IGNORECASE)
_ANNOTATION = re.compile(r"^\s*(?:@|#\[)[\w.]*?(\w+)\s*(?:\(|\]|$)", re.MULTILINE)


def startable(text: str, language: str, first: int, last: int, name: str) -> bool:
    """True when the code shows that a person can start this function: the program's own start, a command
    or a page's handler."""
    if name.lower() == "main":
        return True
    rows = text.split("\n")
    top = first - 1
    while top and rows[top - 1].lstrip().startswith(("@", "#[")):
        top -= 1
    head = "\n".join(rows[top : min(first + 3, last)])
    if any(_HANDLER.search(word) for word in _ANNOTATION.findall(head)):
        return True
    if language != "python":
        return False
    try:
        tree = parse(text)
    except SyntaxError:
        return False
    return any(
        isinstance(node, ast.If)
        and "__main__" in ast.dump(node.test)
        and any(isinstance(n, ast.Call) and getattr(n.func, "id", "") == name for n in ast.walk(node))
        for node in tree.body
    )


def calls(text: str, language: str, first: int, last: int, name: str) -> bool:
    """True when lines first to last of this file call `name`, or hand it on."""
    if language == "python":
        return _python(text, first, last, name)
    code = blank(text, language) if language in _BLANKED else text
    body = _body("\n".join(code.split("\n")[first - 1 : last]))
    return _braced(body.split("\n"), language, name)
