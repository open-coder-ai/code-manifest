"""The page of a whole repository: one file, in the change report's theme, with every list the program counted.

Everything the repository wrote goes through `_e`: hidden characters written out, then escaped.
"""

from __future__ import annotations

import datetime
import posixpath
from collections import Counter
from fnmatch import fnmatchcase

from .. import __version__
from .. import flow as flows
from ..doors import kinds_said
from ..folders import shown
from ..render import _template, current_css, esc, fill, flow_list, flow_picture
from ..visible import written
from . import front as fronts
from . import readme
from .batch import by_session, sentence
from .needs import needed as needed_by
from .scan import Blobs, decoded, tree
from .settings import PAGE, PROMPT, RULES, printable


def _e(value: object, most: int = 0) -> str:
    """Text safe for the page, cut to most characters when given."""
    text = written(printable(str(value)), keep="")
    if most and len(text) > most:
        text = text[:most] + "…"
    return esc(text)


def _name(value: str) -> str:
    """A function's or file's name, never longer than the page takes."""
    return _e(value, PAGE["name_chars"])


def _plural(n: int, word: str, many: str = "") -> str:
    return f"{n:,} {word if n == 1 else many or word + 's'}"


def _sec(title: str, body: str, intro: str = "") -> str:
    return fill("whole_sec.html", title=esc(title), intro=intro, body=body)


def _p(text: str, cls: str = "say") -> str:
    """One paragraph of text that is already safe."""
    return fill("whole_p.html", text=text, **{"class": cls})


def _fold(name: str, meta: str, body: str, shown: bool = False) -> str:
    return fill("whole_fold_open.html" if shown else "whole_fold.html", name=name, meta=meta, body=body)


def _list(items: list[str], cls: str = "plain") -> str:
    return fill("whole_list.html", items="".join(items), **{"class": cls})


def _li(text: str) -> str:
    return fill("whole_item.html", text=text)


def _folded(names: list[str], what: str) -> str:
    """A list of safe items, in a fold when it is long."""
    body = _list([_li(n) for n in names])
    return _fold(what, f"{len(names):,}", body) if len(names) > PAGE["files_folded_over"] else body


def _folder(files: list[str]) -> tuple[str, str]:
    """The last folder the files share, and the first file's name."""
    folder = posixpath.basename(posixpath.commonpath([posixpath.dirname(f) for f in files]))
    return folder, posixpath.basename(files[0])


def _cite(file: str, line: int) -> str:
    return fill("whole_cite.html", at=f"{_name(posixpath.basename(file))}:{line}")


def _special(cases: list | None) -> str:
    """The line after a sentence that names the function's other outcomes."""
    if cases is None:
        return fill("whole_special.html", text="special cases not counted")
    if not cases:
        return ""
    lines = sorted({n for n, _ in cases})
    shown = ", ".join(map(str, lines[: PAGE["lines_shown"]]))
    if len(lines) > PAGE["lines_shown"]:
        shown += f" and {len(lines) - PAGE['lines_shown']} more"
    word = "line" if len(lines) == 1 else "lines"
    return fill("whole_special.html", text=f"and {_plural(len(cases), 'special case')}: {word} {shown}")


class _Page:
    """One read of a repository, laid out as views."""

    def __init__(self, read):
        self.read = read
        self.scan = read.scan
        self.front = fronts.load(read) or {}
        self.files = {f.name: f for f in read.scan.explained}
        self.kept = {id(x): sentence(read.store, x) for x in read.items}
        self.explained = sum(bool(v) for v in self.kept.values())
        self.named = self.front.get("parts", {})

    def part_name(self, n: int) -> str:
        said = self.named.get(str(n))
        if said:
            return said["name"]
        folder, first = _folder(self.read.parts[n - 1])
        if not folder:
            return first
        # Two parts of one folder are told apart by their first file.
        shared = sum(_folder(files)[0] == folder for files in self.read.parts) > 1
        return f"{folder}/ ({first})" if shared else f"{folder}/"

    def part_link(self, n: int) -> str:
        return fill("link.html", href=f"#p{n}", text=_name(self.part_name(n)))

    def measured(self) -> str:
        """The measured share, only for the prompt, writer and language it was measured on."""
        found = PAGE["measured"]
        same = found["prompt_version"] == PROMPT["version"] and found["writer"] == self.read.writer
        if not same or by_session(self.read):
            return PAGE["not_measured"]
        explained = Counter(self.files[x.function.file].language for x in self.read.items if self.kept[id(x)])
        if 2 * explained[found["language"]] <= sum(explained.values()):
            return PAGE["not_measured_language"]
        return f"{found['text']} ({found['date']}, prompt version {found['prompt_version']})"

    # ---- the front page

    def claims(self, key: str) -> str:
        """The sentences of one section of the front page, and in a fold what each stands on."""
        claims = self.front.get(key) or []
        if not claims:
            return ""
        stands = []
        for c in claims:
            names = ", ".join(
                self.part_link(int(on[5:])) if on.startswith("part ") else f"<code>{_name(on)}</code>"
                for on in c["on"]
            )
            stands.append(_li(f'{_e(c["text"])} <span class="quiet">{names}</span>'))
        return "".join(_p(_e(c["text"])) for c in claims) + _fold(
            "What these sentences stand on", "", _list(stands)
        )

    def gold(self) -> str:
        """What the program touches: a line for each thing seen, then one line for everything not seen."""
        rows, unseen = [], []
        for kind, title in PAGE["acts"].items():
            places = sum(k == kind for _, k, _ in self.scan.acts)
            if places:
                rows.append((title, _plural(places, "place")))
            else:
                unseen.append("programs started" if kind == "starts" else "files written or removed")
        needed = needed_by(self.scan.needs)
        if needed:
            rows.append((self.needs_heading(needed), self.other_packages(needed)))
        else:
            unseen.append("packages it needs")
        rights: dict[str, set] = {}
        for file, _, what in self.scan.rights:
            rights.setdefault(what, set()).add(file)
        for what, files in sorted(rights.items()):
            one, many = PAGE["rights"].get(what, PAGE["rights_other"])
            said = one if len(files) == 1 else many.replace("__N__", f"{len(files):,}")
            rows.append((said, _plural(sum(w == what for _, _, w in self.scan.rights), "place")))
        if not rights:
            unseen.append("wide rights")
        counts = Counter(door for _, door, _ in self.scan.doors)
        for group in PAGE["gold"]:
            n = sum(counts[d] for d in group["doors"])
            if n:
                meta = _plural(n, "place")
                if group["doors"] == ["net-out"] and self.only_own():
                    meta += "; " + PAGE["own_addresses"]
                rows.append((group["title"], meta))
            elif group["unseen"]:
                unseen.append(group["unseen"])
        items = "".join(
            fill("whole_gold_item.html", title=esc(title), meta=esc(meta)) for title, meta in rows
        )
        notes = []
        if unseen:
            notes.append(PAGE["not_seen"].replace("__WHAT__", ", ".join(unseen)))
        notes += self.not_scanned()
        if self.scan.needs_not_read:
            files = sorted(set(self.scan.needs_not_read))
            kinds = ", ".join(map(printable, files[: PAGE["lines_shown"]]))
            notes.append(f"{PAGE['needs_not_read']}: {kinds}.")
        if self.scan.acts_not_read:
            languages = ", ".join(sorted({language for _, language in self.scan.acts_not_read}))
            notes.append(f"{PAGE['acts_not_read']}: {languages}.")
        return fill("whole_gold.html", items=items, notes="".join(_p(esc(n), "ccode") for n in notes))

    def not_scanned(self) -> list[str]:
        """What the lines above do not speak of: the files that were not searched."""
        out = []
        left = [
            PAGE["unscanned_" + kind]["one" if n == 1 else "many"].replace("__N__", f"{n:,}")
            for kind, n in (("aside", self.scan.unscanned_aside), ("other", self.scan.unscanned_other))
            if n
        ]
        if left:
            out.append(PAGE["unscanned"].replace("__WHAT__", "; ".join(left)))
        if self.scan.unscanned_kinds:
            kinds = kinds_said(list(self.scan.unscanned_kinds))
            out.append(PAGE["unscanned_kinds"].replace("__KINDS__", kinds))
        return out

    def needs_heading(self, needed) -> str:
        """How many packages the program needs: "at least" while a manifest is not read, or only in part."""
        least = "at least " if self.scan.needs_not_read else ""
        return f"It needs {least}{_plural(len(needed), 'package')}"

    def only_own(self) -> bool:
        """True when every file that uses the network writes no address but this computer's own."""
        files = {file for file, door, _ in self.scan.doors if door == "net-out"}
        return files <= self.scan.own_address

    def read_uses(self, names: list[str]) -> bool:
        """True when what these files use is read: from Python imports only."""
        return all(self.files[name].language == "python" for name in names if name in self.files)

    def start_part(self, out: Counter) -> int:
        """The part that holds the file the program starts in; 0 when no file name says one."""
        for pattern in PAGE["starts_in"]:
            found = [
                n
                for n, names in enumerate(self.read.parts, 1)
                if any(fnmatchcase(f, pattern) or fnmatchcase(f, "*/" + pattern) for f in names)
            ]
            if found:
                return max(found, key=lambda n: (out[n], -n))
        return 0

    def other_packages(self, needed: set) -> str:
        """How many names stand in the files beside the needed ones."""
        other = len({name for _, name, _ in self.scan.packages} - needed)
        return f"{other:,} more named for tools, tests or pinned lists" if other else "named in its manifests"

    def diagram(self) -> str:
        """The parts as boxes; an arrow only where one part uses at least half of the others."""
        n = len(self.read.parts)
        if n < 2:
            return ""
        uses = fronts.part_uses(self.read)
        out = Counter(a for a, _ in uses)
        top = self.start_part(out)
        if not (top and n > 2 and out[top]):
            top = 0
        others = [p for p in range(1, n + 1) if p != top]
        width, bw, bh, gap = 640, 196, 62, 16
        head = 104 if top else 0
        rows = -(-len(others) // 3)
        height = head + rows * (bh + gap)

        def box(x: float, y: float, part: int, wide: int) -> str:
            lines = [""]
            for word in printable(self.part_name(part)).split():
                if len(lines[-1]) + len(word) > PAGE["diagram_wrap"] and lines[-1]:
                    lines.append("")
                lines[-1] = (lines[-1] + " " + word).strip()
            if len(lines) > 3:
                lines = [*lines[:2], lines[2] + "…"]
            text = "".join(
                fill(
                    "whole_text.html",
                    x=str(x + wide / 2),
                    y=str(y + 36 + k * 17 - (len(lines) - 1) * 8),
                    text=_e(line, PAGE["diagram_wrap"] + 4),
                )
                for k, line in enumerate(lines)
            )
            return fill("whole_box.html", n=str(part), x=str(x), y=str(y), w=str(wide), h=str(bh), text=text)

        body = []
        if top:
            body.append(fill("whole_frame.html", y=str(head - 10), h=str(height - head + 4)))
            body.append(box((width - 260) / 2, 0, top, 260))
        for k, part in enumerate(others):
            row, col = divmod(k, 3)
            body.append(box(10 + col * (bw + 16), head + row * (bh + gap), part, bw))
        if top:
            many = f"all {len(others)}" if out[top] == len(others) else f"{out[top]} of the {len(others)}"
            said = (
                f"The part on top is where the program starts. It uses {many} in the frame. "
                "Each part's page says which parts it uses."
            )
        elif uses:
            said = "Each part's page says which parts it uses."
        else:
            said = (
                "Which part uses which is read from Python imports only; none were found between these parts."
            )
        if uses and not all(self.read_uses(names) for names in self.read.parts):
            said = said.replace("Each part's page says which parts it uses.", "").rstrip()
            said += " " + PAGE["uses_read"]
        return fill(
            "whole_diagram.html",
            said=esc(said),
            box=f"-2 -2 {width + 4} {height + 4}",
            label=_e(f"The {n} parts of the program"),
            body="".join(body),
        )

    def front_view(self) -> str:
        parts = []
        for n, names in enumerate(self.read.parts, 1):
            said = self.named.get(str(n))
            functions = sum(x.part == n for x in self.read.items)
            does = (
                said["does"]
                if said
                else _plural(functions, "function") + " in " + _plural(len(names), "file")
            )
            parts.append(fill("whole_part.html", n=str(n), name=_name(self.part_name(n)), does=_e(does)))
        body = readme.box(self.read.repo, self.scan.commit) + self.gold()
        if self.front:
            body += _sec("What it is for", self.claims("purpose"))
            if self.front.get("who"):
                body += _sec("Who uses it, and how it starts", self.claims("who"))
        else:
            body += _sec(
                "What it is for",
                _p(
                    "The front page is not written yet, or the code changed since. The parts below are the program's."
                ),
            )
        body += _sec(
            "Its parts, and how they work together",
            self.diagram() + self.claims("together") + _list(parts, "parts"),
        )
        return body + _sec("Not explained here", _p(self.left_line()))

    def left_line(self) -> str:
        """What was set aside, in one line."""
        seen: Counter = Counter()
        for _, why, functions in self.scan.set_aside:
            seen[why] += functions
        said = [
            f"{n:,} functions in {_e(PAGE['reasons'].get(why, why).lower())}"
            for why, n in seen.most_common()
            if n
        ]
        waiting = len(self.read.items) - self.explained
        first = f"{_plural(waiting, 'function')} not explained. " if waiting else ""
        aside = f"Set aside: {', '.join(said)}. " if said else "No function was set aside. "
        return first + aside + fill("link.html", href="#left", text="See everything left out") + "."

    # ---- ways

    def ways_view(self) -> str:
        out = []
        for way in self.front.get("ways") or []:
            steps = [{**s, "from": _short(s["from"]), "to": _short(s["to"])} for s in way["steps"]]
            marks = [""] * len(steps)
            picture = flow_picture(steps, marks, flows.lane_order(steps, []), printable(way["title"]))
            note = ""
            if way.get("left_out"):
                said = (
                    _plural(way["left_out"], "step")
                    + " left out: the program found no such call in the code."
                )
                note = _p(esc(said), "quiet")
            body = fill("whole_way.html", picture=picture, steps=flow_list(steps, marks)) + note
            out.append(_sec(printable(way["title"]), body))
        if not out:
            return _sec("Ways through it", _p("No way through the program was written for these sentences."))
        return "".join(out)

    # ---- what it touches

    def touches_view(self) -> str:
        with Blobs(self.read.repo) as blobs:
            out = [_p(esc(PAGE["looked"]), "quiet"), _p(esc(PAGE["not_shown"]), "quiet")]
            lines: dict[str, list[str]] = {}
            oids = self.oids()

            def source(file: str, line: int) -> str:
                if file not in lines:
                    data = blobs.read(oids[file]) if file in oids else None
                    lines[file] = decoded(data).split("\n") if data else []
                have = lines[file]
                return _e(have[line - 1].strip(), PAGE["source_chars"]) if 0 < line <= len(have) else ""

            def section(title: str, places: list[tuple[str, int]], own: set[str] = frozenset()) -> str:
                by: dict[str, list[int]] = {}
                for file, line in places:
                    by.setdefault(file, []).append(line)
                folds = "".join(
                    _fold(
                        _name(file),
                        str(len(found)),
                        _list(
                            [_li(f"<code>{source(file, n)}</code> {_cite(file, n)}") for n in found], "hits"
                        )
                        + (_p(esc(PAGE["own_address"]), "quiet") if file in own else ""),
                    )
                    for file, found in by.items()
                )
                return _sec(f"{title} ({len(places)})", folds)

            for kind, title in PAGE["act_titles"].items():
                if places := [(file, line) for file, k, line in self.scan.acts if k == kind]:
                    out.append(section(title, places))
            if self.scan.acts_not_read:
                names = [f"<code>{_name(f)}</code>" for f, _ in self.scan.acts_not_read]
                out.append(_sec(f"{PAGE['acts_not_read']} ({len(names)})", _folded(names, "Files")))
            out.append(self.packages())
            for door, title in PAGE["door_titles"].items():
                places = [(file, line) for file, found, line in self.scan.doors if found == door]
                if places and door != "new-package":
                    out.append(section(title, places, self.scan.own_address if door == "net-out" else set()))
        if self.scan.doors_more:
            out.append(
                _p(
                    esc(f"{self.scan.doors_more:,} more lines in files with very many are not listed."),
                    "quiet",
                )
            )
        return "".join(out)

    def oids(self) -> dict[str, str]:
        """The blob of each file the doors name."""
        wanted = {file for file, _, _ in self.scan.doors + self.scan.acts}
        return {
            shown(name): oid
            for _, oid, _, name in tree(self.read.repo, self.scan.commit)
            if shown(name) in wanted
        }

    def packages(self) -> str:
        """The packages needed, then every place a package is named."""
        needed = sorted(needed_by(self.scan.needs))
        first = _sec(
            self.needs_heading(needed),
            _folded([f"<code>{_name(n)}</code>" for n in needed], "Names"),
        )
        return (first if needed else "") + self.named_packages()

    def named_packages(self) -> str:
        by: dict[str, list[tuple[str, int]]] = {}
        for file, name, line in self.scan.packages:
            by.setdefault(file, []).append((name, line))
        if not by:
            if unread := sorted({*self.scan.needs_not_read, *self.scan.doors_not_read}):
                said = PAGE["no_package_read"].replace("__FILES__", ", ".join(unread[: PAGE["lines_shown"]]))
                return _sec("Packages", _p(_e(said)))
            return _sec("Packages", _p("No file names a package."))
        total = len({name for _, name, _ in self.scan.packages})
        folds = "".join(
            _fold(
                _name(file),
                str(len(found)),
                _list([_li(f"<code>{_name(n)}</code> {_cite(file, line)}") for n, line in found], "hits"),
            )
            for file, found in by.items()
        )
        return _sec(f"Every place a package is named ({_plural(total, 'name')})", folds)

    # ---- parts

    def function(self, item) -> str:
        fn = item.function
        found = self.kept[id(item)]
        if found:
            said, line = _e(found[0]), found[1]
        else:
            why = item.why or "no sentence was written yet"
            said, line = f"<i>Not explained: {_e(why)}.</i>", fn.line
        counted = self.files[fn.file].special
        cases = None if counted is None else counted.get((fn.line, fn.end))
        return fill(
            "whole_fn.html",
            name=_name(fn.name),
            said=said,
            special=_special(cases),
            cite=_cite(fn.file, line),
        )

    def part_view(self, n: int) -> str:
        said = self.named.get(str(n), {})
        items = [x for x in self.read.items if x.part == n]
        by: dict[str, list] = {}
        for x in items:
            by.setdefault(x.function.file, []).append(x)
        uses = sorted(b for a, b in fronts.part_uses(self.read) if a == n)
        facts = []
        if said.get("in"):
            facts.append(("Comes in", _e(said["in"])))
        if said.get("out"):
            facts.append(("Goes out", _e(said["out"])))
        if uses or self.read_uses(self.read.parts[n - 1]):
            facts.append(("Uses", ", ".join(map(self.part_link, uses)) or "no other part seen"))
        body = fill("whole_title.html", text=_name(self.part_name(n)))
        body += _p(_e(said["does"])) if said else ""
        body += fill("facts.html", items="".join(fill("fact.html", label=k, text=v) for k, v in facts))
        every = len(items) <= PAGE["open_up_to"]
        folds = "".join(
            _fold(
                _name(file),
                _plural(len(found), "function"),
                _list(list(map(self.function, found)), "fns"),
                every or i == 0,
            )
            for i, (file, found) in enumerate(by.items())
        )
        return body + _sec(
            f"Every function ({len(items):,})", folds or _p("No function was found in these files.")
        )

    # ---- what was left out

    def left_view(self) -> str:
        scan = self.scan
        out = [fill("whole_title.html", text="What was not explained")]
        missing = [x for x in self.read.items if not self.kept[id(x)]]
        if missing:
            by: dict[str, list] = {}
            for x in missing:
                by.setdefault(x.why or "no sentence was written yet", []).append(x.function)
            folds = "".join(
                _fold(
                    _e(why),
                    f"{len(found):,}",
                    _list([_li(f"<code>{_name(f.name)}</code> {_cite(f.file, f.line)}") for f in found]),
                )
                for why, found in by.items()
            )
            out.append(_sec(f"Functions without a sentence ({len(missing):,})", folds))
        aside: dict[str, list] = {}
        for file, why, functions in scan.set_aside:
            aside.setdefault(why, []).append((file, functions))
        folds = "".join(
            _fold(
                _e(PAGE["reasons"].get(why, why)),
                f"{_plural(len(found), 'file')}, {_plural(sum(n for _, n in found), 'function')}",
                _list([_li(f"<code>{_name(f)}</code>") for f, _ in found]),
            )
            for why, found in sorted(aside.items())
        )
        if folds:
            out.append(_sec(f"Set aside ({_plural(len(scan.set_aside), 'file')})", folds))
        code = scan.code()
        total = sum(f.code_lines for f in code)
        outside = sum(f.outside for f in code)
        rows = [
            f"<code>{_name(f.name)}</code> {f.outside:,} of {_plural(f.code_lines, 'code line')}"
            for f in code
            if f.outside
        ]
        share = f"{outside:,} of {_plural(total, 'code line')} stand in no function and are not explained."
        out.append(
            _sec("Lines outside every function", _p(share) + (_folded(rows, "By file") if rows else ""))
        )
        over, share_of = RULES["limits"]["partial_over"], RULES["limits"]["partial_share"]
        partial = [f for f in code if f.outside > over and f.outside > share_of * f.code_lines]
        for title, names in (
            ("Files read only in part", [f.name for f in partial]),
            ("Code files with no function found", [f.name for f in scan.no_function]),
            ("Files in a language this program does not know", scan.unknown),
            ("Files that could not be read", [f"{n}: {why}" for n, why in scan.unreadable]),
            ("Files too long to search for what they touch", scan.doors_not_read),
        ):
            if names:
                out.append(
                    _sec(
                        f"{title} ({len(names):,})",
                        _folded([f"<code>{_name(n)}</code>" for n in names], "Files"),
                    )
                )
        return "".join(out)


def _short(name: str) -> str:
    """A name short enough for a picture."""
    text = printable(name)
    return text if len(text) <= 40 else text[:39] + "…"


def _views(page: _Page) -> list[tuple[str, str, str, str]]:
    """(anchor, title, group, body) in reading order."""
    views = [
        ("front", "What it is for", "", page.front_view()),
        ("ways", "Ways through it", "", page.ways_view()),
        ("touches", "What it touches", "", page.touches_view()),
    ]
    views += [
        (f"p{n}", page.part_name(n), "Its parts", page.part_view(n))
        for n in range(1, len(page.read.parts) + 1)
    ]
    return [*views, ("left", "Not explained", "End", page.left_view())]


def _foot(page: _Page, today: str) -> str:
    made = (
        f"Code read at commit {page.scan.commit[:10]}. Made {today} by code-manifest {__version__}, "
        f"prompt version {PROMPT['version']}, writer: {page.read.writer} model."
    )
    lines = [
        "The sentences are written by a model and can be wrong: check the line each one cites.",
        page.measured(),
        PAGE["trust"],
        made,
        "No judgement on quality or safety.",
    ]
    return fill("foot.html", lines="".join(fill("foot_line.html", text=_e(t)) for t in lines))


def render(read, today: str | None = None) -> str:
    """The whole page as one HTML file."""
    page = _Page(read)
    today = today or datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    views = _views(page)
    nav, group = [], ""
    for n, (anchor, title, part_of, _) in enumerate(views, 1):
        if part_of == "Its parts" and group != part_of:
            nav.append(fill("whole_group.html", title=part_of))
        group = part_of
        nav.append(fill("toc_link.html", n=str(n), id=anchor, title=_name(title), tag=""))
    nav.append(
        fill("toc_extra.html", **{"class": "all", "href": "#all", "text": "Show everything on one page"})
    )
    here = "".join(
        fill("toc_here.html", n=str(n), title=_name(v[1])).rstrip("\n") for n, v in enumerate(views, 1)
    )
    sections = []
    for n, (anchor, title, _, body) in enumerate(views, 1):
        back = fill("pn_start.html")
        if n > 1:
            back = fill("pn_back.html", id=views[n - 2][0], title=_name(views[n - 2][1]))
        nxt = fill("pn_end.html")
        if n < len(views):
            nxt = fill("pn_next.html", id=views[n][0], title=_name(views[n][1]))
        heading = fill("view_title.html", **{"class": "sr", "n": str(n), "text": _name(title)})
        sections.append(
            fill("view.html", **{"class": "w"}, n=str(n), id=anchor, body=heading + body, back=back, next=nxt)
        )
    purpose = (page.front.get("purpose") or [{}])[0].get("text") or "The whole project, function by function."
    repo = posixpath.basename(page.read.repo.replace("\\", "/"))
    counts = (
        f"{page.explained:,} of {_plural(len(page.read.items), 'function')} explained · "
        f"{_plural(len(page.read.parts), 'part')} · {_plural(len(page.files), 'code file')}"
    )
    size = " xlong" if len(purpose) > 220 else " long"
    hero = fill(
        "hero.html",
        kicker=f"The whole project · {_name(repo)}",
        size=size,
        summary=_e(purpose),
        counts=counts,
    )
    css = _template("styles.css") + _template("flow.css") + _template("whole.css") + current_css(len(views))
    html = fill(
        "page.html",
        title=f"Code manifest: {_name(repo)}, the whole project",
        meta_description="",
        css=css,
        aria_label="The whole project explained",
        word="whole project",
        header_link="",
        hero=hero,
        panel=fill("panel_nav.html", label="Contents", here=here, items="".join(nav)),
        views="".join(sections),
        foot=_foot(page, today),
    )
    return html.encode("utf-8", "replace").decode("utf-8")
