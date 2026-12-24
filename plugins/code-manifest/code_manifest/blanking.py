"""Blank the comments and strings of a text in time that grows with its length.

Each kind of comment and string is tried where it could start, in the language's order, as one pattern of
alternatives would be. What an opening that never closes has been read through is remembered, so the next
opening inside that stretch is not read through it again.
"""

from __future__ import annotations

import re
from collections.abc import Callable

Reader = Callable[[int], int]  # from a start: the position after what starts there, or -1

_PUNCTUATION = "=(,:!&|?{;["
_AFTER = r"(?<=[=(,:!&|?{;\[])"
_STARTS = {
    "go": r"""[/"'`]""",
    "java": r"""[/"']""",
    "csharp": r"""[/"'$@]""",
    "javascript": rf"""[/"'`]|{_AFTER}[ \t]+/""",
    "rust": r"""[/"'br]""",
    "kotlin": r"""[/"']""",
    "php": r"""[/#"']""",
    "shell": r"""[#"']""",
}
_STARTS["typescript"] = _STARTS["javascript"]


def _body(stops: str) -> re.Pattern:
    """Everything up to the first of these characters that no backslash escapes."""
    return re.compile(rf"[^{stops}\\]*(?:\\.[^{stops}\\]*)*", re.DOTALL)


class _Quoted:
    """One kind of quoted text with backslash escapes."""

    def __init__(self, text: str, quote: str, *, one_line: bool):
        self.text = text
        self.quote = quote
        self.body = _body(quote + ("\n" if one_line else ""))
        self.failed = (0, -1)  # a start inside this stretch leads nowhere too

    def __call__(self, at: int) -> int:
        text = self.text
        if text[at] != self.quote or self.failed[0] < at < self.failed[1]:
            return -1
        end = self.body.match(text, at + 1).end()
        if end < len(text) and text[end] == self.quote:
            return end + 1
        self.failed = (at, end)
        return -1


def _between(text: str, opening: str, closing: str) -> Reader:
    """A reader of what runs from the opening to the next closing, over lines too."""
    last = text.rfind(closing)

    def read(at: int) -> int:
        if at + len(opening) > last or not text.startswith(opening, at):
            return -1
        return text.index(closing, at + len(opening)) + len(closing)

    return read


def _matching(text: str, pattern: str) -> Reader:
    """A reader of a pattern that never reads far without matching."""
    compiled = re.compile(pattern, re.DOTALL | re.MULTILINE)

    def read(at: int) -> int:
        found = compiled.match(text, at)
        return found.end() if found else -1

    return read


def _raw_rust(text: str) -> Reader:
    """A reader of r"...", r#"..."# and so on."""
    opening = re.compile(r'b?r(#*)"')
    last: dict[str, int] = {}

    def read(at: int) -> int:
        found = opening.match(text, at)
        if not found:
            return -1
        closing = '"' + found[1]
        if closing not in last:
            last[closing] = text.rfind(closing)
        if found.end() > last[closing]:
            return -1
        return text.index(closing, found.end()) + len(closing)

    return read


class _Template:
    """A template that holds templates in ${...}.

    A failed read leaves every place it passed as one that leads nowhere, in the text of a template or in the
    code of a ${...}.
    """

    _PLAIN = re.compile(r"[^`\\$]+")
    _CODE = re.compile(r"""[^{}`"'\\]+""")
    _BRACED = re.compile(r"\{[^{}`]*\}")

    def __init__(self, text: str):
        self.text = text
        self.inner = (
            _Quoted(text, '"', one_line=True),
            _Quoted(text, "'", one_line=True),
            _Quoted(text, "`", one_line=False),
        )
        self.dead: set[int] = set()
        self.dead_code: set[int] = set()

    def __call__(self, at: int) -> int:
        text = self.text
        if text[at] != "`":
            return -1
        passed: list[int] = []
        here = at + 1
        while here < len(text) and here not in self.dead:
            passed.append(here)
            char = text[here]
            if char == "`":
                return here + 1
            if char == "\\":
                here += 2
            elif char != "$":
                here = self._PLAIN.match(text, here).end()
            elif not text.startswith("{", here + 1):
                here += 1
            else:
                here = self._code(here + 2)
                if here < 0:
                    break
        self.dead.update(passed)
        return -1

    def _code(self, here: int) -> int:
        """The position after the "}" that closes the code of a ${...}, or -1."""
        text = self.text
        passed: list[int] = []
        while here < len(text) and here not in self.dead_code:
            passed.append(here)
            char = text[here]
            if char == "}":
                return here + 1
            if found := self._CODE.match(text, here):
                here = found.end()
                continue
            if char == "{":
                braced = self._BRACED.match(text, here)
                end = braced.end() if braced else -1
            else:
                end = next((e for e in (read(here) for read in self.inner) if e >= 0), -1)
            if end < 0:
                break
            here = end
        self.dead_code.update(passed)
        return -1


class _Expression:
    """A regular expression of JavaScript, written after a mark that can stand before one.

    A "[" opens a class, and where that leads nowhere it is one character like any other. Both ways are
    worked out once for each place.
    """

    _RUN = re.compile(r"[^\\/\n\[]+")
    _SPACE = re.compile(r"[ \t]*")
    _CLASS = re.compile(r"[^\]\\\n]*(?:\\.[^\]\\\n]*)*", re.DOTALL)

    def __init__(self, text: str):
        self.text = text
        self.ends: dict[int, int] = {}  # by place inside an expression, the position after it, or -1
        self.klass = (-1, -1, -1)  # the last class read: its start, where reading stopped, its end

    def __call__(self, at: int) -> int:
        text = self.text
        if at == 0 or text[at - 1] not in _PUNCTUATION:
            return -1
        slash = self._SPACE.match(text, at).end()
        first = slash + 1
        if not text.startswith("/", slash) or first >= len(text) or text[first] in "/\n*":
            return -1
        return next((e for e in map(self._from, self._steps(first)) if e >= 0), -1)

    def _class_end(self, at: int) -> int:
        start, stop, end = self.klass
        if not start < at < stop:
            stop = self._CLASS.match(self.text, at + 1).end()
            end = stop + 1 if self.text.startswith("]", stop) else -1
            self.klass = at, stop, end
        return end

    def _steps(self, here: int) -> list[int]:
        """Where one step from a place inside an expression leads, the preferred way first."""
        text = self.text
        if here >= len(text) or text[here] == "\n":
            return []
        if text[here] == "\\":
            return [here + 2] if here + 1 < len(text) else []
        if text[here] == "[":
            end = self._class_end(here)
            return [end, here + 1] if end >= 0 else [here + 1]
        run = self._RUN.match(text, here)
        return [run.end() if run else here + 1]

    def _from(self, start: int) -> int:
        text, ends = self.text, self.ends
        waiting = [start]
        while waiting:
            here = waiting[-1]
            if here in ends:
                waiting.pop()
                continue
            if text.startswith("/", here):
                ends[here] = here + 1
                continue
            found = -1
            for step in self._steps(here):
                if step not in ends:
                    waiting.append(step)
                    break
                if ends[step] >= 0:
                    found = ends[step]
                    ends[here] = found
                    break
            else:
                ends[here] = found
        return ends[start]


def _comments(text: str) -> list[Reader]:
    return [_between(text, "/*", "*/"), _matching(text, r"//[^\n]*")]


def _readers(text: str, language: str) -> list[Reader]:
    """The language's kinds of comment and string, in the order they are tried."""
    char = _matching(text, r"'(?:\\[^\n]{1,8}?|[^'\\\n])'")
    string = _Quoted(text, '"', one_line=True)
    quote = _Quoted(text, "'", one_line=True)
    if language == "shell":
        return [
            _matching(text, r"(?<![$\w{\\])#[^\n]*"),
            _Quoted(text, '"', one_line=False),
            _matching(text, r"'[^']*'"),
        ]
    comments = _comments(text)
    if language == "go":
        return [*comments, string, char, _between(text, "`", "`")]
    if language in ("java", "kotlin"):
        return [*comments, _between(text, '"""', '"""'), string, char]
    if language == "csharp":
        verbatim = _matching(text, r'[$]?@[$]?"[^"]*(?:""[^"]*)*"')
        return [*comments, _between(text, '"""', '"""'), verbatim, string, char]
    if language in ("javascript", "typescript"):
        templates = [_Template(text), _Quoted(text, "`", one_line=False)]
        return [*comments, string, quote, *templates, _Expression(text)]
    if language == "rust":
        return [*comments, _raw_rust(text), _Quoted(text, '"', one_line=False), char]
    return [*comments, _matching(text, r"#[^\n\[]*"), string, quote]


def blank(text: str, language: str) -> str:
    """The text with every comment and string blanked, its lines kept where they were."""
    starts = re.compile(_STARTS[language])
    readers = _readers(text, language)
    out: list[str] = []
    done = here = 0
    while found := starts.search(text, here):
        at = found.start()
        for read in readers:
            end = read(at)
            if end >= 0:
                lines = text.count("\n", at, end)
                out += (text[done:at], "\n" * lines or " _ ")
                done = here = end
                break
        else:
            here = at + 1
    out.append(text[done:])
    return "".join(out)
