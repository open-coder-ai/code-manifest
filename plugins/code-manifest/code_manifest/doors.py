"""What a change opens or closes, read from the two versions by the program and never by the model."""

from __future__ import annotations

import ast
import json
import re
from collections import Counter
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from pathlib import Path

from .changes import Changes
from .fetched import runs_fetched
from .guards import SAYS as GUARD_SAYS
from .guards import guards
from .ids import git_names, read_source
from .logical import call_from, joined, only_printed, plain, quoted_at
from .names import shown
from .pyparse import parse

_DATA = json.loads((Path(__file__).parent / "data" / "doors.json").read_text(encoding="utf-8"))
SENTENCES: dict[str, str] = _DATA["sentences"]
# Kinds that are read and tested but not shown; the data says why.
HELD = frozenset(_DATA["held"]["kinds"])
_LIMITS = _DATA["limits"]
_SIGNALS = [
    {
        **s,
        "regex": re.compile(s["pattern"]),
        **{k: re.compile(s[k]) for k in ("origin", "unless", "unless_file", "defines") if k in s},
    }
    for s in _DATA["signals"]
]
_SHEBANGS = [(re.compile(pattern), kind) for pattern, kind in _DATA["shebangs"]]
_SCRIPT_ADDRESS = re.compile(_DATA["script_address"])
# A redirect that writes to what follows it, and where one command of a line ends.
_INTO = re.compile(r">\s{0,9}[\"']?[^\s;&|<>]{0,120}$")
_PARTS = re.compile(r"[;&|]")
_REDIRECT = re.compile(r"^\d?[<>]")
_HIDDEN = [{**s, "regex": re.compile(s["pattern"])} for s in _DATA["hidden"]]
_LOCAL = re.compile(_DATA["local_address"])
_ADDRESS = re.compile(_DATA["address"])
_HOME = re.compile(next(s["home"] for s in _DATA["python"] if "home" in s))
_LOOPBACK = re.compile(r"^(?:localhost$|127\.|::1$)")
_INSTALL = re.compile(_DATA["installs"]["pattern"])
_SAYS = _DATA["says"] | {
    s["name"]: s["says"] for part in ("signals", "python", "hidden") for s in _DATA[part]
}
_HOST = re.compile(r"(?:https?|wss?)://([^/\s'\"`)?#]{1,200})")
_TOLD = 60
# Kinds where one more place counts, though the project has the same one already.
_COUNTED = frozenset(_DATA["counted"])
# Names that hold the word of a key and mark a place in a list.
_PAGE_MARKER = re.compile(_DATA["page_markers"])
_SAYING = frozenset(["shell", "docker", "workflow"])
# Anything on a line that could say where to: a URL, user@host:, a number address, or a quoted name with a dot.
_MAY_BE_ADDRESS = re.compile(
    r"""://|[\w.-]@[\w.-]+:|\b\d{1,3}(?:\.\d{1,3}){3}\b|["'`][^"'`\s]*(?:\.[A-Za-z]{2}|localhost)[^"'`\s]*["'`]"""
)
_UNUSUAL = re.compile(_DATA["package_keys"]["unusual"])
_PATHS = {s["name"]: re.compile(s["pattern"]) for s in _DATA["python"] if "pattern" in s}
_COMMENTS = tuple(_DATA["comment_starts"])
_VERSION = re.compile(r"\d+(?:\.\d+)+")
_REQUIREMENT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]{0,100})")
_SKIP = json.loads((Path(__file__).parent / "data" / "skip_files.json").read_text(encoding="utf-8"))
_QUOTED = re.compile(r"\"((?:[^\"\\]|\\.){0,300})\"|'([^']{0,300})'")
_PACKAGE_LISTS = re.compile(
    r"^(?:project/dependencies|project\.optional-dependencies/.*|dependency-groups/.*"
    r"|build-system/requires|tool\.uv/dev-dependencies)$"
)
_PLACE_PAIR = re.compile(
    r"\b(git|path|registry|source|branch|tag|rev|ref)[\"']?\s{0,9}(?:=>|=|:)\s{0,9}[\"']([^\"']{0,300})[\"']"
)
_DOTNET = re.compile(
    r"<Package(?:Reference|Version)\s{1,9}(?:Include|Update)\s{0,9}=\s{0,9}\"([\w.-]{1,100})\""
)
_POETRY = re.compile(r"^tool\.poetry(?:\.group\.[^.]{1,80})?\.(?:dev-)?dependencies$")


@dataclass(frozen=True)
class Hit:
    """One thing seen in one version: its id, what tells it apart, and its line."""

    door: str
    key: tuple
    line: int
    about: str = ""
    # For a use of the network: its line holds nothing that could be an address.
    unaddressed: bool = False
    # The last line of the logical line it stands on, when that is split over several.
    end: int = 0
    # The signal whose words are said, when the key is the address it names.
    says: str = ""


def kind_of(file: str, text: str = "") -> str | None:
    """The kind of a file, which says the signals that read it: by its name, and for a script without an
    ending by its first line."""
    named = next((k for k, globs in _DATA["kinds"] if any(fnmatchcase(file, g) for g in globs)), None)
    if named == "instructions" and _only_docs(file):
        return None
    if named or "." in file.rsplit("/", 1)[-1] or not text.startswith("#!"):
        return named
    first = text.split("\n", 1)[0][:200]
    return next((kind for pattern, kind in _SHEBANGS if pattern.search(first)), None)


def _only_docs(file: str) -> bool:
    """True for a page of the documentation that stands in a folder named like an agent's."""
    *folders, name = file.split("/")
    rule = _DATA["docs"]
    return any(f in rule["folders"] for f in folders) and not (
        name in rule["names"] or any(f.startswith(".") for f in folders)
    )


def _read_alike(one: str, other: str) -> bool:
    """True when the same content is read the same way under either name."""

    def how(file: str) -> tuple:
        name = file.rsplit("/", 1)[-1]
        special = name if name in ("setup.py", "setup.cfg") else ""
        return kind_of(file), is_test_file(file), "." in name, special

    return how(one) == how(other)


def _squeeze(text: str) -> str:
    return " ".join(text.split())


def _chunks(line: str):
    """A line in pieces short enough that no pattern takes long on it."""
    size, step = _LIMITS["line_chars"], _LIMITS["line_chars"] - _LIMITS["overlap"]
    if len(line) <= size:
        yield 0, line
        return
    for start in range(0, len(line), step):
        yield start, line[start : start + size]


def _in_run(lines: list[str]) -> list[bool]:
    """For each workflow line, whether it is part of a run step's script."""
    out, under = [], None
    for line in lines:
        indent = len(line) - len(line.lstrip())
        if under is not None and line.strip() and indent <= under:
            under = None
        found = re.match(r"\s{0,40}(?:-\s{1,9})?(?:run|script)\s{0,9}:(.*)$", line[:2000])
        if found and found[1].strip()[:1] in ("|", ">"):
            under = line.index(line.lstrip()[0]) + (2 if line.lstrip().startswith("- ") else 0)
        out.append(bool(found) or under is not None)
    return out


def _under_on(lines: list[str]) -> list[bool]:
    """For each workflow line, whether it is the `on:` key or stands under it."""
    out, under = [], False
    for line in lines:
        if line[:1] not in ("", " ", "\t", "#"):
            under = bool(re.match(r"[\"']?on[\"']?\s{0,9}:", line))
        out.append(under)
    return out


def _package(name: str, place: str, line: int) -> Hit:
    """A package by the one name its spellings share."""
    if "://" not in name and not name.startswith(("@", "-")):
        name = re.sub(r"[-_.]+", "-", name).lower() if "/" not in name else name
    # Where it is taken from, and no version written beside that: a new version is the same thing.
    where = " ".join(f"{key}={value}" for key, value in _PLACE_PAIR.findall(place))
    return Hit("new-package", ("installed", name, where or place), line)


def _packages_of_command(rest: str):
    """(name, unusual place) of every package an install command names."""
    words = rest.split()
    source, skip = "", ""
    names = []
    for word in words:
        word = word.strip("\"'")
        if _REDIRECT.match(word):
            break
        if skip:
            source = word if skip in _DATA["installs"]["sources"] else source
            skip = ""
        elif word.split("=", 1)[0] in _DATA["installs"]["sources"] and "=" in word:
            source = word.split("=", 1)[1]
        elif word in _DATA["installs"]["with_value"]:
            skip = word
        elif not word or word.startswith(("-", ".", "/", "$")):
            continue
        elif "://" in word or word.startswith("git+"):
            names.append((word, word))
        elif found := re.match(r"(@?[A-Za-z0-9][\w./-]{0,100})", word):
            names.append((found[1], ""))
    return [(name, place or source) for name, place in names]


def line_hits(text: str, kind: str, only: frozenset | None = None, file: str = "") -> list[Hit]:
    """What the line signals of one kind of file see in a text."""
    out = []
    lines = text.split("\n")
    runs = _in_run(lines) if kind == "workflow" else None
    triggers = _under_on(lines) if kind == "workflow" else None
    signals = [
        s
        for s in _SIGNALS
        if kind in s["kinds"]
        and (only is None or s["door"] in only)
        and (not file or "files" not in s or any(fnmatchcase(file, g) for g in s["files"]))
        and not ("unless_file" in s and s["unless_file"].search(text))
    ]
    remarks = kind not in ("instructions", "command")
    addressed = set(_SCRIPT_ADDRESS.findall(text)) if kind in ("code", "html") else set()
    for n, last, line in joined(text, kind, file):
        if not line.strip() or (remarks and line.lstrip().startswith(_COMMENTS)):
            continue
        taken = set()
        for offset, part in _chunks(line):
            for s in signals:
                if (s.get("in_run") and not runs[n - 1]) or (s.get("under_on") and not triggers[n - 1]):
                    continue
                for found in _matches(s, part, addressed):
                    if (s["name"], offset + found.start()) in taken:
                        continue
                    taken.add((s["name"], offset + found.start()))
                    if _not_meant(s, kind, part, found):
                        continue
                    what = found.groupdict().get("what") or call_from(part, found.start(), found.end())
                    about = _about(s, found)
                    out.append(Hit(s["door"], (s["name"], plain(what)), n, about, end=last))
            if kind in _DATA["installs"]["kinds"] and (only is None or "new-package" in only):
                for found in _INSTALL.finditer(part):
                    if ("", offset + found.start()) in taken or (
                        kind in _SAYING and only_printed(part, found.start())
                    ):
                        continue
                    taken.add(("", offset + found.start()))
                    for name, place in _packages_of_command(found["rest"]):
                        out.append(replace(_package(name, place, n), end=last))
    # Downloading and running is the stronger word for the same line.
    piped = {h.line for h in out if h.door == "download-run"}
    # The plainer sign of a fetch speaks only where the one that reads an address is silent.
    addressed_lines = {h.line for h in out if h.key[0] == "script request to an address"}
    return [
        h
        for h in out
        if not (h.door == "net-out" and h.line in piped)
        and not (h.key[0] == "fetch of a variable" and h.line in addressed_lines)
    ]


def _not_meant(signal: dict, kind: str, part: str, found: re.Match) -> bool:
    """True for a match that names the thing and does not do it."""
    if signal["door"] == "keys-read" and _PAGE_MARKER.match(found.groupdict().get("what") or ""):
        return True
    printed = kind in _SAYING and not signal.get("even_printed") and not found[0].startswith("$")
    if printed and only_printed(part, found.start()):
        return True
    if "defines" in signal and signal["defines"].search(part):
        return True
    return kind == "code" and signal["name"] == "eval in a script" and quoted_at(part, found.start())


def _matches(signal: dict, part: str, addressed: set):
    """Where a signal holds on one piece of a line."""
    seen = set()
    for found in signal["regex"].finditer(part):
        seen.add(found.start())
        if "unless" not in signal or not _only_written(signal["unless"], part, found.start()):
            yield found
    if addressed and "origin" in signal:
        # A value the file gives an address to is one, whatever it is called.
        for found in signal["origin"].finditer(part):
            if found.start() not in seen and found["arg"] in addressed:
                yield found


def _only_written(unless: re.Pattern, part: str, at: int) -> bool:
    """True when the command around this place deletes or writes what it names, and reads nothing."""
    start = max((m.end() for m in _PARTS.finditer(part, 0, at)), default=0)
    stop = _PARTS.search(part, at)
    command = part[start : stop.start() if stop else len(part)]
    return bool(unless.search(command) or _INTO.search(part[start:at]))


def _placed(hit: Hit) -> Hit:
    """A use of the network is told apart by the address it names, when one is written out."""
    if hit.door != "net-out" or not hit.about or any(c in hit.about for c in "${}%<"):
        return hit
    return replace(hit, key=("an address", hit.about.lower()), says=hit.says or hit.key[0])


def _about(signal: dict, found: re.Match) -> str:
    """The one thing a line signal can name: an address, a key file, a variable or a right."""
    if signal["door"] == "net-out":
        host = _HOST.search(found[0])
        return host[1] if host else ""
    if signal["name"] == "a key file":
        return found[0]
    return found.groupdict().get("what") or ""


def said(hit: Hit, file: str) -> str:
    """What this one change does, in a few words, with the thing it names."""
    name, about = hit.says or hit.key[0], hit.about
    if hit.door == "agent-rules":
        name, about = "settings" if kind_of(file) == "settings" else "instructions", ""
    elif hit.door == "new-package" and name == "installed":
        name, about = "from an unusual place" if hit.key[2] else "installed", hit.key[1]
    elif hit.door == "runs-at-install" and name in _DATA["package_keys"]["scripts"]:
        name, about = "a script at install", name
    elif hit.door == "hidden-text":
        about = hit.key[1]
    elif name == "a workflow may write":
        about = about.partition(":")[0]
    # The name comes from the change: only what can be seen of it, and not much of it.
    about = "".join(c for c in about if c.isprintable()).strip()
    if len(about) > _TOLD:
        about = about[:_TOLD] + "…"
    phrase = _SAYS.get(name, SENTENCES[hit.door])
    if about:
        return f"{phrase}: {about}"
    return f"{phrase}; the address is not in this line" if hit.unaddressed else phrase


def hidden_hits(text: str) -> list[Hit]:
    """Characters a person cannot see; the key holds the line, so a moved one is not new."""
    out = []
    if text.isascii():
        return out
    for n, line in enumerate(text.removeprefix("\ufeff").split("\n"), 1):
        for s in _HIDDEN:
            if found := s["regex"].search(line):
                out.append(Hit("hidden-text", (s["name"], f"U+{ord(found[0]):04X}", _squeeze(line)), n))
    return out


def rule_hits(text: str) -> list[Hit]:
    """Every line of an instruction or settings file that says something."""
    return [
        Hit("agent-rules", (_VERSION.sub("N", _squeeze(line).rstrip(",")),), n)
        for n, line in enumerate(text.split("\n"), 1)
        if any(c.isalnum() for c in line)
    ]


def _find_line(lines: list[str], name: str, start: int = 0) -> int:
    return next((n for n, line in enumerate(lines[start:], start + 1) if name in line), 1)


def _package_json(text: str) -> list[Hit]:
    """Packages and install-time scripts, by name, from the file read as JSON."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return []
    if not isinstance(data, dict):
        return []
    lines = text.split("\n")
    keys = _DATA["package_keys"]
    out = []
    for part in keys["dependencies"]:
        found = data.get(part)
        for name, spec in found.items() if isinstance(found, dict) else ():
            spec = str(spec)
            place = spec if _UNUSUAL.search(spec) else ""
            out.append(_package(name, place, _find_line(lines, f'"{name}"')))
    scripts = data.get("scripts")
    for name, command in scripts.items() if isinstance(scripts, dict) else ():
        if name in keys["scripts"]:
            line = _find_line(lines, f'"{name}"')
            out.append(Hit("runs-at-install", (name, _squeeze(str(command))), line))
    return out


def _manifest(text: str, kind: str) -> list[Hit]:
    """Packages of the other manifests, by name."""
    out = []
    section = ""
    for n, raw in enumerate(text.split("\n"), 1):
        line = raw[: _LIMITS["line_chars"]].strip()
        if not line or line.startswith(("#", "//")):
            continue
        name, spec = None, line
        if kind == "requirements":
            if line.startswith(("--index-url", "--extra-index-url", "-i ", "--find-links", "--trusted-host")):
                name = line
            elif found := re.match(r"(?:-e\s{1,9})?((?:git\+|https?://)\S{1,300})", line):
                name = spec = found[1]
            elif found := _REQUIREMENT.match(line):
                name, spec = found[1], line.partition("@")[2].strip()
        elif kind == "go-mod":
            if found := re.match(
                r"(?:require\s{1,9}|replace\s{1,9})?([\w.-]{1,80}\.[a-z]{2,9}/\S{1,200})", line
            ):
                name, spec = found[1], line if "=>" in line else ""
        elif kind == "gemfile":
            if found := re.match(r"gem\s{1,9}[\"']([\w.-]{1,100})[\"']", line):
                name, spec = found[1], line if re.search(r"\b(?:git|path|source):", line) else ""
        elif line.startswith("["):
            section = line
        elif (
            kind == "cargo"
            and "dependencies" in section
            and (found := re.match(r"([\w-]{1,100})\s{0,9}=(.{0,300})", line))
        ):
            name, spec = found[1], found[2]
        if name:
            # A Gemfile line keeps a spec only when it names a place.
            out.append(_package(name, spec if kind == "gemfile" or _UNUSUAL.search(spec) else "", n))
    return out


def _pyproject(text: str) -> list[Hit]:
    """Packages of the tables of a pyproject.toml that list packages, and of no other list."""
    out, section, key, depth = [], "", "", 0
    for n, raw in enumerate(text.split("\n"), 1):
        line = raw[: _LIMITS["line_chars"]].strip()
        if not line or line.startswith("#"):
            continue
        bare = _QUOTED.sub('""', line).partition("#")[0]
        if not depth:
            if found := re.match(r"\[\[?\s{0,9}([^\]]{1,200}?)\s{0,9}\]", line):
                section, key = found[1], ""
                continue
            found = re.match(r"[\"']?([\w.-]{1,100})[\"']?\s{0,9}=", line)
            key = found[1] if found else ""
            if _POETRY.match(section) and key and key != "python":
                out.append(_package(key, line if _UNUSUAL.search(line) else "", n))
        if _PACKAGE_LISTS.match(f"{section}/{key}"):
            # An inline table inside a list names a group, not a package.
            for found in _QUOTED.finditer(re.sub(r"\{[^}]{0,200}\}", "", line)):
                said_so = found[1] or found[2] or ""
                if name := _REQUIREMENT.match(said_so):
                    out.append(_package(name[1], said_so if "://" in said_so else "", n))
        depth = max(depth + bare.count("[") - bare.count("]"), 0)
    return out


def _setup_cfg(text: str) -> list[Hit]:
    """Packages a setup.cfg asks for."""
    out, section, key = [], "", ""
    for n, raw in enumerate(text.split("\n"), 1):
        line = raw[: _LIMITS["line_chars"]]
        if not line.strip() or line.lstrip().startswith(("#", ";")):
            continue
        value = line.strip()
        if line.startswith("["):
            section, key = value.strip("[]"), ""
            continue
        if not line[0].isspace():
            key, _, value = (part.strip() for part in line.partition("="))
        wanted = section == "options.extras_require" or (
            section == "options" and key in ("install_requires", "setup_requires", "tests_require")
        )
        if wanted and (name := _REQUIREMENT.match(value)):
            out.append(_package(name[1], value if "://" in value else "", n))
    return out


def _setup_py(text: str) -> list[Hit]:
    """Packages a setup.py hands to setup(), read by its tree."""
    try:
        tree = parse(text)
    except SyntaxError:
        return []
    named: dict[str, list[ast.expr]] = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AugAssign)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name):
                    named.setdefault(target.id, []).append(node.value)
    out, todo, taken = [], [], set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _last(node.func) == "setup":
            todo += [k.value for k in node.keywords if k.arg and k.arg.endswith(("_require", "_requires"))]
    while todo:
        part = todo.pop()
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            if name := _REQUIREMENT.match(part.value):
                out.append(_package(name[1], part.value if "://" in part.value else "", part.lineno))
        elif isinstance(part, ast.Name) and part.id not in taken:
            taken.add(part.id)
            todo += named.get(part.id, [])
        elif isinstance(part, ast.Dict):
            todo += part.values
        else:
            todo += [n for n in ast.iter_child_nodes(part) if isinstance(n, ast.expr)]
    return out


class _Python:
    """The signals of one Python file read by its syntax tree."""

    def __init__(self, tree: ast.Module):
        self.nodes = list(ast.walk(tree))
        self.written: set[int] = set()
        self.names: dict[str, str] = {}
        for node in self.nodes:
            if isinstance(node, ast.Import):
                for a in node.names:
                    self.names[a.asname or a.name.split(".")[0]] = (
                        a.name if a.asname else a.name.split(".")[0]
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                for a in node.names:
                    self.names[a.asname or a.name] = f"{node.module}.{a.name}"
        self.made: dict[str, str] = {}
        for node in self.nodes:
            pairs = []
            if isinstance(node, ast.Assign):
                pairs = [(t, node.value) for t in node.targets]
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                pairs = [(i.optional_vars, i.context_expr) for i in node.items]
            for target, value in pairs:
                if isinstance(target, ast.Name) and isinstance(value, ast.Call):
                    self.made[target.id] = self.dotted(value.func, follow=False) + "()"

    def dotted(self, node: ast.expr, follow: bool = True) -> str:
        """The full name a called expression stands for, as far as the file says."""
        parts: list[str] = []
        for _ in range(12):
            if isinstance(node, ast.Attribute):
                parts.append(node.attr)
                node = node.value
            elif isinstance(node, ast.Call):
                parts.append("()")
                node = node.func
            else:
                break
        if not isinstance(node, ast.Name):
            root = "?"
        elif follow and node.id in self.made:
            root = self.made[node.id]
        else:
            root = self.names.get(node.id, node.id)
        for part in reversed(parts):
            root += part if part == "()" else "." + part
        return root

    def _writes(self) -> None:
        """Every node that only names what is deleted or written, so that it is not taken for a read."""
        rule = _DATA["writes"]
        for node in self.nodes:
            if not isinstance(node, ast.Call):
                continue
            name = self.dotted(node.func)
            parts: list[ast.AST] = []
            if name in rule["calls"]:
                parts = [*node.args]
            elif name in ("open", "io.open"):
                modes = [*node.args[1:2], *(k.value for k in node.keywords if k.arg == "mode")]
                if any(isinstance(m, ast.Constant) and set("wax") & set(str(m.value)) for m in modes):
                    parts = [node]
            elif isinstance(node.func, ast.Attribute) and node.func.attr in rule["methods"]:
                parts = [node.func.value]
            self.written.update(id(n) for part in parts for n in ast.walk(part))

    def hits(self) -> list[Hit]:
        out: list[Hit] = []
        self._writes()
        for node in self.nodes:
            if id(node) in self.written:
                continue
            if isinstance(node, ast.Call):
                self._call(node, out)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._routes(node, out)
            elif isinstance(node, ast.Assign):
                self._assign(node, out)
            elif isinstance(node, ast.Dict):
                self._unverified(node, out)
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
                if self.dotted(node.value) != "os.environ":
                    continue
                self._environ(node.slice, node, out)
            elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
                self._joined(node, out)
        self._addresses(out)
        piped = {h.line for h in out if h.door == "download-run"}
        return [h for h in out if not (h.door == "net-out" and h.line in piped)]

    def _imported(self, name: str) -> bool:
        """True when a called name starts from something the file imports."""
        return name.split(".")[0] in {full.split(".")[0] for full in self.names.values()}

    def _speaks(self) -> bool:
        return any(full.split(".")[0] in _DATA["web_clients"] for full in self.names.values())

    def _connects(self, node: ast.Call, name: str) -> bool:
        """True when a call given verify= is one that connects somewhere."""
        parts = name.split(".")
        if parts[0] in _DATA["web_clients"] or parts[0] == "jwt":
            return True
        first = node.args[0] if node.args else None
        address = _last(first).lower().endswith(("url", "uri", "endpoint")) if first else False
        address |= isinstance(first, ast.Constant) and "://" in str(first.value)
        return self._speaks() and (parts[-1] in _DATA["web_methods"] or address)

    def _session(self, node: ast.expr) -> bool:
        """True when an object whose verify is set is one that connects somewhere."""
        name = self.dotted(node)
        if name.split(".")[0] in _DATA["web_clients"]:
            return True
        last = name.rstrip("()").rsplit(".", 1)[-1].lower()
        return self._speaks() and bool(re.search(r"sess|client|http|^s$|^api$", last))

    def _environ(self, key: ast.expr, node: ast.AST, out: list[Hit]) -> None:
        name = key.value if isinstance(key, ast.Constant) and isinstance(key.value, str) else ""
        if _PATHS["a key from the environment"].search(name) and not _PAGE_MARKER.match(name):
            out.append(Hit("keys-read", ("a key from the environment", name), node.lineno, name))

    def _addresses(self, out: list[Hit]) -> None:
        """The outside addresses something calls: not one that only stands in the file."""
        modules = _DATA["network_modules"]
        if not any(name == m or name.startswith(m + ".") for name in self.names.values() for m in modules):
            return
        takers = {*_DATA["address_takers"]}
        for rule in _DATA["python"]:
            if rule["door"] == "net-out" and rule["type"] == "call":
                takers.update(rule["calls"])
        senders = self._senders(takers)
        bound = self._bound()
        # An address is counted once where it is written, however many calls use it.
        called: dict[tuple[str, int], None] = {}
        for node in self.nodes:
            if not isinstance(node, ast.Call):
                continue
            if self.dotted(node.func) in takers:
                given = [*node.args[:2], *(k.value for k in node.keywords if k.arg == "url")]
            elif _last(node.func) in senders:
                given = [*node.args, *(k.value for k in node.keywords)]
            else:
                continue
            for part in given:
                called.update(dict.fromkeys(_strings_of(part, bound)))
        for text, line in called:
            if " " not in text and (found := _ADDRESS.match(text)) and not _LOCAL.search(text):
                out.append(Hit("net-out", ("an address", found[0].lower()), line, _host(found[0])))

    def _senders(self, takers: set[str]) -> set[str]:
        """The names of this file's functions that send, themselves or through another of them."""
        defs = [n for n in self.nodes if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        calls = {
            d: [(self.dotted(c.func), _last(c.func)) for c in ast.walk(d) if isinstance(c, ast.Call)]
            for d in defs
        }
        found: set[str] = set()
        for _ in range(4):
            found |= {
                d.name for d in defs if any(full in takers or short in found for full, short in calls[d])
            }
        return found

    def _bound(self) -> dict[str, list[tuple[str, int]]]:
        """The texts each name of the file is given: by an assignment or as a parameter's default."""
        pairs: list[tuple[str, ast.expr]] = []
        for node in self.nodes:
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                pairs += [(_last(t), node.value) for t in targets]
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = [*node.args.posonlyargs, *node.args.args]
                last = args[len(args) - len(node.args.defaults) :]
                pairs += [(a.arg, v) for a, v in zip(last, node.args.defaults, strict=True)]
        bound: dict[str, list[tuple[str, int]]] = {}
        for _ in range(2):
            for name, value in pairs:
                if name:
                    bound[name] = list(dict.fromkeys([*bound.get(name, []), *_strings_of(value, bound)]))[:20]
        return bound

    def _joined(self, node: ast.expr, out: list[Hit], reads: bool = False) -> None:
        """A key file that is opened, or a path to one from a home folder; any other mention is silent."""
        # ast.walk goes by depth: the parts are put back in the order they are written.
        written = sorted(
            (n for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)),
            key=lambda n: (n.lineno, n.col_offset),
        )
        text = "/".join(n.value.strip("/") for n in written)
        home = any(
            isinstance(n, ast.Call) and self.dotted(n.func).endswith((".home", ".expanduser"))
            for n in ast.walk(node)
        )
        if not (reads or home or _HOME.search(text)):
            return
        if found := _PATHS["a key file"].search("/" + text + "/" * text.endswith((".ssh", ".gnupg"))):
            out.append(Hit("keys-read", ("a key file", found[0]), node.lineno, found[0]))

    def _assign(self, node: ast.Assign, out: list[Hit]) -> None:
        value = node.value
        said = str(value.value) if isinstance(value, ast.Constant) else self.dotted(value)
        for rule in (r for r in _DATA["python"] if r["type"] == "assign"):
            for target in node.targets:
                if isinstance(target, ast.Attribute) and rule["attributes"].get(target.attr) == said:
                    if target.attr == "verify" and not self._session(target.value):
                        continue
                    out.append(Hit(rule["door"], (rule["name"], target.attr), node.lineno))

    def _unverified(self, node: ast.Dict, out: list[Hit]) -> None:
        """A table of options that says a token's signature is not to be verified."""
        for key, value in zip(node.keys, node.values, strict=True):
            named = isinstance(key, ast.Constant) and key.value == "verify_signature"
            if named and isinstance(value, ast.Constant) and value.value is False:
                out.append(Hit("check-off", ("signature check turned off", "verify_signature"), value.lineno))

    def _routes(self, node: ast.AST, out: list[Hit]) -> None:
        for rule in (r for r in _DATA["python"] if r["type"] == "route"):
            for d in node.decorator_list:
                if not (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.args):
                    continue
                path = d.args[0].value if isinstance(d.args[0], ast.Constant) else None
                verb = d.func.attr in rule["verbs"] and isinstance(path, str) and path.startswith("/")
                if verb or d.func.attr in rule["routes"]:
                    out.append(Hit(rule["door"], (rule["name"], d.func.attr, ast.dump(d.args[0])), d.lineno))

    def _call(self, node: ast.Call, out: list[Hit]) -> None:
        name = self.dotted(node.func)
        first = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "url"), None)
        fixed = isinstance(first, ast.Constant)
        if name in ("os.getenv", "os.environ.get") and first is not None:
            self._environ(first, node, out)
        if name in _DATA["python_commands"] and first is not None:
            self._command(first, node, out)
        for rule in _DATA["python"]:
            kind, door, known = rule["type"], rule["door"], name in rule.get("calls", ())
            key = None
            if kind == "call" and known and (door != "net-out" or self._imported(name)):
                texts = [a.value for a in node.args[:2] if isinstance(a, ast.Constant)]
                local = door == "net-out" and any(isinstance(t, str) and _LOCAL.search(t) for t in texts)
                if not (local or (door == "outside-in" and _loopback(node))):
                    key = (rule["name"], name.rsplit(".", 1)[-1], ast.dump(first) if first else "")
            elif kind == "eval" and known and first is not None and not fixed:
                key = (rule["name"], name)
            elif kind == "shell" and known and first is not None and not fixed:
                shell = name.startswith("os.") or name.endswith(("getoutput", "_shell"))
                if shell or any(k.arg == "shell" and _true(k.value) for k in node.keywords):
                    key = (rule["name"], name)
            elif kind == "fetch-run" and known and first is not None:
                calls = (self.dotted(n.func) for n in ast.walk(first) if isinstance(n, ast.Call))
                if any(c.startswith(("urllib.request.urlopen", "requests.get", "httpx.get")) for c in calls):
                    key = (rule["name"], name)
            elif kind == "keyword":
                for k in node.keywords:
                    want = rule["keywords"].get(k.arg or "")
                    if want is None or _other_commands(k.value, rule.get("commands")):
                        continue
                    if k.arg == "verify" and not self._connects(node, name):
                        continue
                    if (
                        want == "*"
                        or (isinstance(k.value, ast.Constant) and k.value.value is want)
                        or (
                            isinstance(want, str)
                            and isinstance(k.value, ast.Constant)
                            and k.value.value == want
                        )
                    ):
                        out.append(Hit(door, (rule["name"], name, k.arg), k.value.lineno))
            elif kind == "paths" and known:
                self._joined(node, out, name in rule["reads"])
            elif kind == "mode" and (known or (name.endswith(".chmod") and "chmod" in name)):
                numbers = [a.value for a in node.args if isinstance(a, ast.Constant) and type(a.value) is int]
                if numbers and numbers[-1] & 0o002:
                    key = (rule["name"], oct(numbers[-1]))
            elif kind == "umask" and known and fixed and first.value == 0:
                key = (rule["name"], name)
            if key:
                url = first.value if fixed and isinstance(first.value, str) else ""
                about = _host(url) if door == "net-out" else ""
                out.append(Hit(door, key, node.lineno, about, end=node.end_lineno or 0))

    def _command(self, first: ast.expr, node: ast.Call, out: list[Hit]) -> None:
        """A command written out in the code, read as a shell line."""
        parts = first.elts if isinstance(first, (ast.List, ast.Tuple)) else [first]
        words = []
        for part in parts:
            if isinstance(part, ast.JoinedStr):
                words.append(
                    "".join(str(v.value) if isinstance(v, ast.Constant) else "$X" for v in part.values)
                )
            elif isinstance(part, ast.Constant) and isinstance(part.value, str):
                words.append(part.value)
            else:
                words.append("$X")
        for hit in line_hits(" ".join(words).replace("\n", " "), "command"):
            out.append(Hit(hit.door, hit.key, node.lineno, hit.about))


def _host(url: str) -> str:
    found = _HOST.match(url)
    return found[1] if found else ""


def _last(node: ast.expr) -> str:
    """The last part of a name: what a function or a value is called where it stands."""
    if isinstance(node, ast.Name):
        return node.id
    return node.attr if isinstance(node, ast.Attribute) else ""


def _strings_of(node: ast.expr, bound: dict) -> list[tuple[str, int]]:
    """The texts an expression is made of, with their lines; a list, set or table is not looked into."""
    out, todo = [], [node]
    while todo:
        part = todo.pop()
        if isinstance(part, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
            continue
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            out.append((part.value, part.lineno))
        elif isinstance(part, (ast.Name, ast.Attribute)) and _last(part) in bound:
            out += bound[_last(part)]
        todo.extend(n for n in ast.iter_child_nodes(part) if isinstance(n, (ast.expr, ast.keyword)))
    return out


def _loopback(node: ast.Call) -> bool:
    """True when a server is given this computer's own address."""
    given = [*node.args[:2], *(k.value for k in node.keywords if k.arg == "host")]
    return any(
        isinstance(n, ast.Constant) and isinstance(n.value, str) and _LOOPBACK.match(n.value)
        for part in given
        for n in ast.walk(part)
    )


def _other_commands(node: ast.expr, commands: list | None) -> bool:
    """True for a table written out whose every key names a command that does not run at install or build."""
    if not (commands and isinstance(node, ast.Dict)):
        return False
    return all(isinstance(k, ast.Constant) and k.value not in commands for k in node.keys)


def _true(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is True


def python_hits(text: str) -> list[Hit] | None:
    """What the syntax tree of a Python file holds; None when it cannot be read as one."""
    try:
        return _Python(parse(text)).hits()
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def is_test_file(file: str) -> bool:
    """True for a file that only tries the code, by the folder it is in or by its name."""
    rule = _DATA["test_files"]
    *folders, name = file.split("/")
    return any(f in rule["folders"] for f in folders) or any(fnmatchcase(name, g) for g in rule["names"])


def _counts(hit: Hit, file: str) -> bool:
    """False for what a test file is not read for."""
    return not (is_test_file(file) and hit.door in _DATA["test_files"]["kinds"])


def hits(text: str, file: str, every: bool = False) -> tuple[list[Hit], bool]:
    """Everything seen in one version of a file, and whether a Python file was read by its lines only;
    with every, also what a test file is not read for."""
    kind = kind_of(file, text)
    by_lines = False
    out = hidden_hits(text)
    if kind in _DATA["agent_rules"]["kinds"]:
        out += rule_hits(text)
    name = file.rsplit("/", 1)[-1]
    if kind == "python":
        found = python_hits(text)
        by_lines = found is None
        out += line_hits(text, "code") if found is None else found
        out += _setup_py(text) if name == "setup.py" and found is not None else []
    elif name == "setup.cfg":
        out += _setup_cfg(text)
    elif kind == "pyproject":
        out += _pyproject(text)
    elif kind == "package-json":
        out += _package_json(text) + line_hits(
            text, kind, frozenset({"download-run", "net-out", "check-off"})
        )
    elif kind == "dotnet":
        out += [
            # A .NET package's name is shown as it is written.
            Hit("new-package", ("installed", found[1], ""), n)
            for n, line in enumerate(text.split("\n"), 1)
            for found in _DOTNET.finditer(line[: _LIMITS["line_chars"]])
        ]
        out += line_hits(text, kind, file=file)
    elif kind in ("requirements", "go-mod", "cargo", "gemfile"):
        out += _manifest(text, kind)
    elif kind:
        out += line_hits(text, kind, file=file)
    if kind == "code":
        out += [
            Hit("download-run", ("runs what it fetched", name), line) for name, line in runs_fetched(text)
        ]
    if kind == "workflow":
        out = [each for h in out for each in _rights(h)]
    out = [_placed(h) for h in out]
    if not every:
        out = [h for h in out if _counts(h, file)]
    lines = text.split("\n")
    for at, h in enumerate(out):
        if h.door == "net-out" and not h.about and not _MAY_BE_ADDRESS.search(lines[h.line - 1]):
            out[at] = replace(h, unaddressed=True)
    return out, by_lines


def _rights(hit: Hit) -> list[Hit]:
    """A workflow's right to write is told by the right, at whatever level: not by the workflow's name."""
    if hit.key[0] != "a workflow may write":
        return [hit]
    said_so = hit.key[1]
    rights = (
        ["all"] if "write-all" in said_so else re.findall(r"([\w-]{1,40})\s{0,9}:\s{0,9}write\b", said_so)
    )
    return [replace(hit, key=(hit.key[0], right), about=right) for right in rights]


def _needle(hit: Hit) -> str:
    """A word every file that holds the same thing has, to find the files worth reading; empty for any."""
    if hit.door == "hidden-text":
        return chr(int(hit.key[1].removeprefix("U+"), 16))
    parts = hit.key if hit.door == "agent-rules" else hit.key[1:]
    if hit.key[0] == "a workflow may write":
        parts = hit.key[1:] if hit.key[1] != "all" else ("write-all",)
    words = []
    for part in map(str, parts):
        # A key made of a syntax tree holds the code's own words between quotes.
        if re.match(r"\w{1,40}\(", part):
            part = " ".join(a or b for a, b in _QUOTED.findall(part))
        words += re.findall(r"[^\W_]{3,}" if hit.door == "new-package" else r"\w{3,}", part)
    return max(words, key=len, default="")


def elsewhere(repo: str, commit: str, needles: list[str]) -> list[str]:
    """The files of a commit that hold one of the words, in whatever case."""
    out: dict[str, None] = {}
    size = _LIMITS["needles"]
    for start in range(0, len(needles), size):
        asked = [part for n in needles[start : start + size] for part in ("-e", n)]
        listed = git_names(repo, "grep", "-a", "-i", "-l", "-z", "-F", "--no-textconv", *asked, commit, "--")
        out.update(
            dict.fromkeys(shown(name.partition(":")[2]) for name in (listed or "").split("\0") if name)
        )
    return list(out)


def _standing(
    repo: str, commit: str, wanted: dict[tuple, str], read: set[str], tests: bool | None = None
) -> tuple[dict[tuple, tuple[str, int]], bool]:
    """Which of the wanted things stand in a file of the commit that the change left alone, each with one
    place, and whether all the files worth reading were read. With tests False only the program is asked;
    with tests True only the test files, for everything they hold."""
    found: dict[tuple, tuple[str, int]] = {}
    if not wanted:
        return found, True
    needles = sorted(set(wanted.values()))
    hidden = any(door == "hidden-text" for door, _ in wanted)
    left = _LIMITS["project_chars"]
    for file in elsewhere(repo, commit, [""] if "" in needles else needles):
        skipped = any(fnmatchcase(file, p) or fnmatchcase(file, "*/" + p) for p in _SKIP["patterns"])
        may = kind_of(file) or "." not in file.rsplit("/", 1)[-1] or hidden or file.endswith("setup.cfg")
        if file in read or skipped or not may or (tests is not None and is_test_file(file) != tests):
            continue
        text = read_source(repo, commit, file) or ""
        if len(text) > _LIMITS["file_chars"]:
            continue
        if len(text) > left:
            return found, False
        left -= len(text)
        for h in hits(text, file, every=tests is True)[0]:
            if (h.door, h.key) in wanted:
                found.setdefault((h.door, h.key), (file, h.line))
        if len(found) == len(wanted):
            break
    return found, True


def _changed_spans(changes: Changes) -> dict[str, list[list]]:
    """Per file, the changed line ranges at base and at head."""
    spans: dict[str, list[list]] = {}
    for file, sides in [*changes.python.items(), *((r["file"], r) for r in changes.regions)]:
        mine = spans.setdefault(file, [[], []])
        mine[0].extend(sides["old"])
        mine[1].extend(sides["new"])
    return spans


def kind_name(file: str) -> str:
    """What the page calls the kind of a file that no rule reads."""
    name = file.rsplit("/", 1)[-1]
    return "." + name.rsplit(".", 1)[1] if "." in name else ""


def kinds_said(kinds: list[str]) -> str:
    """The kinds of file as a line names them."""
    listed = [f"{kind} files" for kind in sorted(kinds) if kind]
    if "" in kinds:
        listed.append("files without an ending")
    most = _LIMITS["shown"]
    more = len(listed) - most
    return ", ".join(listed[:most]) + (f" and {more} more kinds" if more > 0 else "")


def _from_tests(repo: str, base: str, found: list, tried: dict, read: set[str]) -> list:
    """The rows, each new one of the program with its place in a test file before, where one was seen."""
    wanted = {
        (row[0], row[6]): _needle(Hit(row[0], row[6], 0))
        for row in found
        if row[1] == "new" and not row[8] and not is_test_file(row[7]) and (row[0], row[6]) not in tried
    }
    places = {thing: (name, line) for thing, (_, name, line) in tried.items()}
    places |= _standing(repo, base, wanted, read, True)[0]
    out = []
    for row in found:
        door, move, _, _, _, told, thing, name, _ = row
        if move == "new" and not row[8] and not is_test_file(name) and (door, thing) in places:
            file, line = places[door, thing]
            before = {"file": file, "start_line": line, "end_line": line, "commit": base}
            told = (told[0], f"{told[1]}; {_DATA['from_tests']}")
            row = (*row[:5], told, *row[6:8], before)
        out.append(row)
    return out


def _added(rows: list, before: list) -> list:
    """Of the head's rows, as many of each thing as the changed files now have more than they had."""

    def places(side: list) -> Counter:
        # A right is a workflow's, however many of its jobs ask for it.
        once = {(h.door, h.key, file) for h, file, *_ in side if h.key[0] == "a workflow may write"}
        each = [(h.door, h.key) for h, *_ in side if h.key[0] != "a workflow may write"]
        return Counter(each + [(door, key) for door, key, _ in once])

    had, has = places(before), places(rows)
    left = {thing: count - had[thing] for thing, count in has.items()}
    out = []
    for row in rows:
        thing = (row[0].door, row[0].key)
        if left[thing] > 0:
            left[thing] -= 1
            out.append(row)
    return out


def _removed(safety: list, base: str) -> list:
    """A row for each safety line the changed files have less of than they had; a move is not one less."""
    left = Counter(row[0] for row in safety[0]) - Counter(row[0] for row in safety[1])
    out = []
    for which, line, file, name, _ in sorted(safety[0], key=lambda r: (not r[4], r[2], r[1])):
        if left[which] > 0:
            left[which] -= 1
            told = (True, GUARD_SAYS[which])
            out.append(("check-off", "gone", file, line, base, told, ("taken out", which), name, None))
    return out


def _visible(name: str) -> str:
    """A file's name as a sentence may hold it."""
    name = "".join(c for c in name if c.isprintable())
    return name if len(name) <= _TOLD else "…" + name[-_TOLD:]


def _same_rules(old: str, new: str) -> bool:
    """True when an instruction or settings file says the same in another layout."""
    if not old or not new:
        return False
    try:
        return json.loads(old) == json.loads(new)
    except (ValueError, RecursionError):
        return old.split() == new.split()


def looked(found: dict, skipped: int = 0) -> str:
    """How much of the change was scanned: "all", "partly" or "unread". The page and the terminal both ask."""
    if not (found.get("unscanned") or found.get("too_large") or skipped):
        return "all"
    return "unread" if found.get("nothing_scanned") else "partly"


def doors(repo: str, base: str, head: str, changes: Changes) -> dict:
    """What the change adds to the project or takes out of it, by id, each with a citation.

    New: the thing stands nowhere in the project before; for the counted kinds, the changed files have one
    place more than they had, and a place that was there already is named. Gone: nowhere after. For a file that is not a
    test file, the project is the program alone: what comes out of a test is new, what goes into one is gone.
    """
    spans = _changed_spans(changes)
    for new, old in changes.renamed.items():
        if new in changes.edited or not _read_alike(old, new):
            spans.setdefault(new, [[], []])
    seen: list[list[tuple[Hit, str, bool, str]]] = [[], []]
    # What the changed test files held before, with what they are not read for: (not changed, name, line).
    tried: dict[tuple, tuple[bool, str, int]] = {}
    # What the test files are not read for, as the head has it: (kind, key) to file.
    quiet: dict[tuple, str] = {}
    # The safety lines of the program's changed files, per side: (which, line, file, name, changed).
    safety: list[list[tuple]] = [[], []]
    by_lines, too_large, left = [], [], _LIMITS["change_chars"]
    unscanned: set[str] = set()
    scanned = 0
    for file in sorted(spans):
        names = changes.path(file, 0), file
        alike = _read_alike(*names)
        texts = [
            read_source(repo, commit, name) or "" for commit, name in zip((base, head), names, strict=True)
        ]
        size = max(map(len, texts))
        if size > _LIMITS["file_chars"] or size > left:
            too_large.append(file)
            continue
        left -= size
        if any(
            kind_of(name, text) or name.endswith("setup.cfg") for name, text in zip(names, texts, strict=True)
        ):
            scanned += 1
        else:
            unscanned.add(kind_name(file))
        relaid = _same_rules(*texts)
        for side, text in enumerate(texts):
            found, lines_only = hits(text, file if alike else names[side], every=True)
            if lines_only:
                by_lines.append(file)
            if not is_test_file(names[side]):
                for which, line in guards(text, kind_of(names[side], text), names[side]):
                    changed = any(lo <= line <= hi for lo, hi in spans[file][side])
                    safety[side].append((which, line, file, names[side], changed))
            for hit in found:
                if hit.door in HELD or (relaid and hit.door == "agent-rules"):
                    continue
                near = any(lo <= max(hit.end, hit.line) and hit.line <= hi for lo, hi in spans[file][side])
                if side == 0 and is_test_file(names[0]):
                    place = (not near, names[0], hit.line)
                    tried[hit.door, hit.key] = min(place, tried.get((hit.door, hit.key), place))
                if side == 1 and not _counts(hit, names[side]):
                    quiet[hit.door, hit.key] = names[side]
                if _counts(hit, names[side]):
                    seen[side].append((hit, file, near, names[side]))
    found = []
    # What the other side's changed files hold: in the program alone, and anywhere.
    held = [
        [{(h.door, h.key) for h, _, _, name in side if tests or not is_test_file(name)} for side in seen]
        for tests in (False, True)
    ]
    read = [{changes.path(file, side) for file in spans if file not in too_large} for side in (0, 1)]
    partly = False
    for side, move, commit, other in ((1, "new", head, base), (0, "gone", base, head)):
        # The changed lines are asked first, so one line for a file cites what the change wrote or took.
        ordered = sorted(seen[side], key=lambda s: (not s[2], s[1], s[0].line))
        for tests in (False, True):
            rows = [s for s in ordered if is_test_file(s[3]) == tests]
            counted = [s for s in rows if side and s[0].door in _COUNTED]
            others = [s for s in rows if not (side and s[0].door in _COUNTED)]
            project = None if tests else False
            wanted = {
                (h.door, h.key): _needle(h)
                for h, *_ in others
                if (h.door, h.key) not in held[tests][1 - side]
            }
            standing, whole = _standing(repo, other, wanted, read[1 - side], project)
            partly |= not whole
            for hit, file, _, name in others:
                if (hit.door, hit.key) in wanted and (hit.door, hit.key) not in standing:
                    told = (bool(hit.about), said(hit, name))
                    found.append((hit.door, move, file, hit.line, commit, told, hit.key, name, None))
            before = [s for s in seen[0] if tests or not is_test_file(s[3])]
            added = _added(counted, before)
            wanted = {
                (h.door, h.key): _needle(h)
                for h, *_ in added
                if (h.door, h.key) not in {(o.door, o.key) for o, *_ in before}
            }
            standing, whole = _standing(repo, base, wanted, read[0], project)
            partly |= not whole
            for hit, file, _, name in added:
                told, place = said(hit, name), None
                same = [(n, h.line) for h, f, _, n in before if (h.door, h.key) == (hit.door, hit.key)]
                if (hit.door, hit.key) in standing:
                    same.append(standing[hit.door, hit.key])
                if same:
                    where, line = next((x for x in same if x[0] == name), same[0])
                    told = f"{told}; {_DATA['already'].format(file=_visible(where))}"
                    place = {"file": where, "start_line": line, "end_line": line, "commit": base}
                found.append(
                    (hit.door, move, file, hit.line, commit, (bool(hit.about), told), hit.key, name, place)
                )
    found = _from_tests(repo, base, found, tried, read[0])
    found += _removed(safety, base)
    had = {(h.door, h.key) for h, *_ in seen[0]} | set(tried)
    in_tests = sorted({_visible(name) for thing, name in quiet.items() if thing not in had})
    order = list(SENTENCES)
    kept: dict[tuple, tuple] = {}
    for door, move, file, line, commit, told, thing, name, before in sorted(
        found, key=lambda f: (order.index(f[0]), f[2], f[1] != "new", f[3])
    ):
        # One line for a whole instruction file and direction; else one per id and line.
        key = (door, move, file) if door == "agent-rules" else (door, move, file, line)
        # Of two signals on one line, the one that can name the thing speaks.
        if key not in kept or told[0] > kept[key][5][0]:
            kept[key] = (door, move, file, line, commit, told, thing, name, before)
    # An instruction file that says something new is shown as that; "gone" is for one that only says less.
    for door, move, file in [k for k in kept if k[0] == "agent-rules" and k[1] == "gone"]:
        if (door, "new", file) in kept:
            del kept[door, move, file]
    # One line for one thing in a file, however many jobs or calls of the file have it.
    things: dict[tuple, tuple] = {}
    for row in kept.values():
        things.setdefault((row[0], row[1], row[2], row[6]), row)
    most = _LIMITS["kept"]
    lines = [
        {
            "door": door,
            "move": move,
            "says": told[1],
            "citation": {"file": name, "start_line": line, "end_line": line, "commit": commit},
            **({"before": before} if before else {}),
        }
        for door, move, _, line, commit, told, _, name, before in list(things.values())[:most]
    ]
    return {
        "found": lines,
        "more": max(len(things) - most, 0),
        "lines_only": sorted(set(by_lines)),
        "too_large": too_large,
        **({"partly": True} if partly else {}),
        **({"in_tests": in_tests} if in_tests else {}),
        **({"unscanned": sorted(unscanned)} if unscanned else {}),
        **({} if scanned else {"nothing_scanned": True}),
    }
