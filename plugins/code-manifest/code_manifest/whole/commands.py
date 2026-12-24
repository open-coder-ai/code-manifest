"""The commands `whole plan`, `next`, `take` and `state`."""

from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
from collections import Counter
from pathlib import Path

from .. import outfile
from ..doors import HELD
from ..gitexe import GitMissing
from ..ids import resolve
from . import front, page, writers
from .batch import batches, items, prompt, take
from .keep import Store, check_writer
from .parts import label, parts
from .scan import Scan, run_git, scan
from .settings import CLIENT, PAGE, PRICE, RULES, WholeError, message, printable

_STATES = ("explained", "waiting", "not explained")


def add_parser(sub: argparse._SubParsersAction) -> None:
    """The `whole` group of commands."""
    group = sub.add_parser("whole", help="explain a whole repository: plan, next, take, state")
    commands = group.add_subparsers(dest="whole_cmd", required=True)
    helps = {
        "plan": "what would be explained, and what it would cost; writes nothing",
        "next": "print the next batch's prompt",
        "take": "check an answer and keep its good sentences",
        "state": "what is explained, waiting and not explained",
        "front": "print the front page's prompt",
        "page": "draw the page of the whole repository",
        "write": "have helpers write the waiting sentences and the front page",
    }
    for name, said in helps.items():
        p = commands.add_parser(name, help=said)
        p.add_argument("repo")
        if name == "take":
            p.add_argument("answer", help="a file holding the answer, or - to read it from standard input")
            p.add_argument("--front", action="store_true", help="the answer is the front page's")
            p.add_argument("--at", default="HEAD", help="with --front: the commit (default HEAD)")
            p.add_argument("--writer", default=RULES["writer"], help="with --front: who wrote the sentences")
        else:
            p.add_argument("--at", default="HEAD", help="the commit to read (default HEAD)")
            p.add_argument("--writer", default=RULES["writer"], help="who writes the sentences")
        if name in ("next", "take"):
            p.add_argument("--batch", type=int, help="the batch, for helpers that work side by side")
        if name == "write":
            p.add_argument("--at-once", type=int, default=CLIENT["at_once"], help="helpers side by side")
            p.add_argument("--max-usd", type=float, help="start no new helper once this much is used")
            p.add_argument(
                "--small", help="the client's name of its smallest model, which writes the sentences"
            )
            p.add_argument(
                "--middle", help="the client's name of a middle model, which writes the front page"
            )
        if name == "page":
            p.add_argument("--out", help="write the page here instead of .code-manifest/whole")
        p.add_argument("--json", action="store_true")


def run(a: argparse.Namespace) -> int:
    """Run one command of the group."""
    try:
        return _COMMANDS[a.whole_cmd](a)
    except (WholeError, GitMissing, OSError) as exc:
        print(printable(str(exc)), file=sys.stderr)
        return 1


def _top(repo: str) -> str:
    """The work folder of the repository that holds repo."""
    try:
        top = run_git(repo, "find the repository", "rev-parse", "--show-toplevel")
    except (WholeError, OSError) as exc:
        raise WholeError(message("not_git", repo=repo)) from exc
    return top.decode("utf-8", "surrogateescape").rstrip("\r\n")


def _say_earlier(store: Store, found: list) -> None:
    """Say why sentences kept by an earlier version are asked for again, until the first new one is kept."""
    if any(x.state == "explained" for x in found):
        return
    if n := sum(map(store.earlier, {x.key for x in found})):
        print(message("earlier_records", n=n), file=sys.stderr)


class _Read:
    """One commit of a repository, read and matched with what is kept."""

    def __init__(self, repo: str, rev: str, writer: str):
        self.repo = _top(repo)
        self.writer = check_writer(writer)
        commit = resolve(self.repo, rev)
        if not commit:
            raise WholeError(message("no_commit", rev=rev))
        self.store = Store(self.repo)
        self.scan: Scan = scan(self.repo, commit)
        self.parts = parts(self.scan.code())
        self.items = items(self.repo, self.scan, self.parts, self.store, self.writer)
        _say_earlier(self.store, self.items)
        self.batches = batches(self.items)

    def waiting(self, batch: list) -> list:
        """The functions of a batch that still need a sentence."""
        return [x for x in batch if x.state == "waiting"]


def _counts(read: _Read) -> dict:
    """How many functions are in each state, and why some are not explained."""
    found = Counter(x.state for x in read.items)
    reasons = Counter(x.why for x in read.items if x.state == "not explained")
    return {
        "functions": len(read.items),
        **{state.replace(" ", "_"): found[state] for state in _STATES},
        "not_explained_why": dict(sorted(reasons.items())),
    }


def _files(found: Scan) -> dict:
    """The five lists of files; every file the commit keeps is in exactly one."""
    return {
        "explained": [f.name for f in found.explained],
        "set_aside": [{"file": name, "why": why, "functions": n} for name, why, n in found.set_aside],
        "no_function": [f.name for f in found.no_function],
        "language_not_known": found.unknown,
        "unreadable": [{"file": name, "why": why} for name, why in found.unreadable],
    }


def _function_list(read: _Read) -> list[dict]:
    """Every function with its part, state and special cases; `special` is null where not counted."""
    files = {f.name: f for f in read.scan.explained}
    most = RULES["limits"]["special_listed"]
    out = []
    for item in read.items:
        fn = item.function
        counted = files[fn.file].special
        found = None if counted is None else counted.get((fn.line, fn.end))
        out.append(
            {
                "file": fn.file,
                "name": fn.name,
                "line": fn.line,
                "end": fn.end,
                "part": item.part,
                "state": item.state,
                "special": None if found is None else [{"line": n, "kind": k} for n, k in found[:most]],
                "special_more": 0 if found is None else max(len(found) - most, 0),
            }
        )
    return out


def _special_line(listed: list[dict]) -> str:
    """The special cases of all functions in one line."""
    counted = [f for f in listed if f["special"] is not None]
    total = sum(len(f["special"]) + f["special_more"] for f in counted)
    having = sum(bool(f["special"]) for f in counted)
    return f"special cases: {total} in {having} functions; not counted for {len(listed) - len(counted)} functions"


def _coverage(found: Scan) -> dict:
    """How much of the read files' code stands in no function, file by file, and the files read only in part."""
    limits = RULES["limits"]
    files = [{"file": f.name, "code_lines": f.code_lines, "outside": f.outside} for f in found.code()]
    partial = [
        row
        for row in files
        if row["outside"] > limits["partial_over"]
        and row["outside"] > limits["partial_share"] * row["code_lines"]
    ]
    return {
        "code_lines": sum(row["code_lines"] for row in files),
        "outside": sum(row["outside"] for row in files),
        "read_in_part": [row["file"] for row in partial],
        "files": files,
    }


def _coverage_lines(found: dict) -> list[str]:
    """The coverage as counted and named lines."""
    share = round(100 * found["outside"] / found["code_lines"]) if found["code_lines"] else 0
    names = found["read_in_part"]
    return [
        f"code lines in no function: {found['outside']} of {found['code_lines']} ({share}%)",
        f"read only in part: {len(names)}" + (f" ({_named(names)})" if names else ""),
    ]


def _price(read: _Read, to_ask: int) -> dict | None:
    """What asking would cost by the measured table; None where nothing was measured."""
    measured = PRICE["writers"].get(read.writer)
    languages = {f.language for f in read.scan.explained}
    if not measured or not languages <= set(measured["languages"]):
        return None
    seconds = to_ask * measured["helper_seconds_per_function"] / measured["at_once"]
    # The front page is written again when any sentence changes.
    front_page = PRICE["front"] if to_ask else {"usd": 0, "seconds": 0}
    seconds += front_page["seconds"]
    return {
        "usd": round(to_ask * measured["usd_per_function"] + front_page["usd"], 2),
        "minutes": math.ceil(seconds / 60),
        "date": PRICE["date"],
        "measured_on": PRICE["measured_on"],
    }


def _described(read: _Read) -> dict:
    """Everything `plan` says, as data."""
    helpers = writers.find_client(read.repo) is not None
    by_name = {f.name: f for f in read.scan.code()}
    described = []
    for n, names in enumerate(read.parts, 1):
        described.append(
            {
                "part": n,
                "label": label(names),
                "files": names,
                "functions": sum(len(by_name[name].functions) for name in names),
                "lines": sum(by_name[name].lines for name in names),
            }
        )
    to_ask = sum(len(read.waiting(b)) for b in read.batches)
    return {
        "commit": read.scan.commit,
        "writer": read.writer,
        "parts": described,
        **_counts(read),
        "function_list": _function_list(read),
        "coverage": _coverage(read.scan),
        "to_ask": to_ask,
        "at_once": CLIENT["at_once"],
        "helpers": helpers,
        "batches": sum(bool(read.waiting(b)) for b in read.batches),
        "files": _files(read.scan),
        "doors": [{"id": door, "file": name, "line": line} for name, door, line in read.scan.doors],
        "doors_more": read.scan.doors_more,
        "doors_held": sorted(HELD),
        "doors_not_read": read.scan.doors_not_read,
        "price": _price(read, to_ask) if helpers else None,
        "other_language": any(
            f.language not in PRICE["writers"][PRICE["other_languages"]["writer"]]["languages"]
            for f in read.scan.explained
        ),
    }


def _named(names: list[str]) -> str:
    """A few names, and how many more there are."""
    most = RULES["limits"]["names_shown"]
    more = f" and {len(names) - most} more" if len(names) > most else ""
    return ", ".join(printable(n) for n in names[:most]) + more


def _file_lines(files: dict) -> list[str]:
    """The five lists as counted and named lines."""
    total = sum(len(v) for v in files.values())
    out = [
        f"files git keeps: {total}",
        f"  explained (they hold functions to explain): {len(files['explained'])}",
    ]
    aside = Counter(row["why"] for row in files["set_aside"])
    seen: Counter = Counter()
    for row in files["set_aside"]:
        seen[row["why"]] += row["functions"]
    out.append(f"  set aside: {len(files['set_aside'])}")
    out += [f"    {why}: {aside[why]} files, {seen[why]} functions" for why in sorted(aside)]
    for title, key in (("no function found", "no_function"), ("language not known", "language_not_known")):
        out.append(f"  {title}: {len(files[key])}" + (f" ({_named(files[key])})" if files[key] else ""))
    unread = [f"{row['file']}: {row['why']}" for row in files["unreadable"]]
    out.append(f"  unreadable: {len(unread)}" + (f" ({_named(unread)})" if unread else ""))
    return out


def _function_line(counts: dict) -> str:
    """The functions by state in one line."""
    return (
        f"functions: {counts['functions']} (explained {counts['explained']}, waiting {counts['waiting']}, "
        f"not explained {counts['not_explained']})"
    )


def _helper_lines(found: dict) -> list[str]:
    """Who would write the sentences, said before any price."""
    if not found["helpers"]:
        return [message("no_helpers")]
    batch = f"helpers: one for each batch, at most {found['at_once']} side by side, on the {found['writer']} model"
    return [batch + "; then one for the front page on the middle model", message("helpers_how")]


def _plan(a: argparse.Namespace) -> int:
    """Print the plan; nothing is written."""
    found = _described(_Read(a.repo, a.at, a.writer))
    if a.json:
        print(json.dumps(found))
        return 0
    out = [f"code-manifest whole: plan for commit {found['commit'][:12]}", f"parts: {len(found['parts'])}"]
    out += [
        f"  {p['part']}. {printable(p['label'])}: {len(p['files'])} files, {p['functions']} functions"
        for p in found["parts"]
    ]
    out.append(_function_line(found))
    out.append(_special_line(found["function_list"]))
    out += _coverage_lines(found["coverage"])
    out += _file_lines(found["files"])
    doors = Counter(d["id"] for d in found["doors"])
    listed = "; ".join(f"{PAGE['door_titles'][door]}: {n}" for door, n in sorted(doors.items()))
    more = f"; and {found['doors_more']} more lines" if found["doors_more"] else ""
    out.append(f"lines worth a look, by kind: {listed or 'none seen'}{more}")
    out.append(PAGE["not_shown"])
    if unread := found["doors_not_read"]:
        out.append(f"too long to be looked through for these: {len(unread)} ({_named(unread)})")
    out.append(f"to ask: {found['to_ask']} functions in {found['batches']} batches")
    out += [message("sent"), *_helper_lines(found)]
    price = found["price"]
    if price:
        out.append(f"cost: about ${price['usd']:.2f}; minutes: about {price['minutes']}")
        out.append(f"  measured {price['date']} on {price['measured_on']}")
    else:
        out.append("cost: unmeasured")
        other = PRICE["other_languages"]
        if found["helpers"] and found["writer"] == other["writer"] and found["other_language"]:
            out.append("  " + other["text"])
    print("\n".join(out))
    return 0


def _next(a: argparse.Namespace) -> int:
    """Print the prompt of a batch and note what it asks."""
    read = _Read(a.repo, a.at, a.writer)
    of = len(read.batches)
    number = a.batch
    if number is None:
        number = next((i for i, b in enumerate(read.batches, 1) if read.waiting(b)), None)
    elif not 1 <= number <= of:
        raise WholeError(message("no_batch", n=number, of=of))
    asked = read.waiting(read.batches[number - 1]) if number else []
    if not asked:
        print(message("nothing_waiting"), file=sys.stderr)
        if a.json:
            print(json.dumps({"batch": None, "of": of}))
        return 0
    text = prompt(read.repo, asked, read.scan)
    records = [
        {"id": i, "key": x.key, "line": x.function.line, "end": x.function.end, "holes": x.function.holes}
        for i, x in enumerate(asked, 1)
    ]
    read.store.write("asked", str(number), {"functions": records})
    if a.json:
        print(json.dumps({"batch": number, "of": of, "functions": len(asked), "prompt": text}))
    else:
        print(f"batch {number} of {of}: {len(asked)} functions", file=sys.stderr)
        print(text, end="")
    return 0


def _answer(path: str) -> str:
    """The answer's text, read up to the limit; a larger one reads as unreadable."""
    limit = RULES["limits"]["answer_bytes"]
    try:
        if path == "-":
            data = sys.stdin.buffer.read(limit + 1)
        else:
            with Path(path).open("rb") as handle:
                data = handle.read(limit + 1)
    except OSError as exc:
        raise WholeError(message("answer_unread", path=path)) from exc
    return data.decode("utf-8", "replace") if len(data) <= limit else ""


def _take(a: argparse.Namespace) -> int:
    """Check an answer to an asked batch, or with --front the front page's."""
    if a.front:
        result = front.take(_Read(a.repo, a.at, a.writer), _answer(a.answer))
        if a.json:
            print(json.dumps(result))
        else:
            print("front page: kept" if result["kept"] else "front page: not kept")
            for why in result["left_out"]:
                print(f"  left out: {why}")
        return 0 if result["kept"] else 1
    store = Store(_top(a.repo))
    waiting = store.asked()
    number = a.batch
    if number is None and len(waiting) > 1:
        raise WholeError(message("which_batch", batches=", ".join(map(str, waiting))))
    number = number if number is not None else next(iter(waiting), 0)
    asked = store.read("asked", str(number))
    if not asked:
        raise WholeError(message("not_asked", n=number))
    result = take(store, asked, _answer(a.answer), session=True)
    store.drop("asked", str(number))
    if a.json:
        print(json.dumps({"batch": number, **result}))
        return 0
    print(f"batch {number}: kept {result['kept']} of {len(asked['functions'])}")
    if result["unreadable"]:
        print("the answer holds no JSON with a list of functions")
    for title, key in (("asked once more", "again"), ("not explained", "not_explained")):
        for row in result[key]:
            print(f"  {title}: id {row['id']}: {row['why']}")
    return 0


def _state(a: argparse.Namespace) -> int:
    """Print what is explained, waiting and not explained."""
    read = _Read(a.repo, a.at, a.writer)
    counts, files, listed = _counts(read), _files(read.scan), _function_list(read)
    if a.json:
        said = {"commit": read.scan.commit, "writer": read.writer, **counts, "function_list": listed}
        print(json.dumps({**said, "coverage": _coverage(read.scan), "files": files}))
        return 0
    out = [f"code-manifest whole: state at commit {read.scan.commit[:12]}", _function_line(counts)]
    out += [f"  not explained, {printable(why)}: {n}" for why, n in counts["not_explained_why"].items()]
    out += [_special_line(listed), *_coverage_lines(_coverage(read.scan))]
    print("\n".join([*out, *_file_lines(files)]))
    return 0


def _front(a: argparse.Namespace) -> int:
    """Print the front page's prompt."""
    read = _Read(a.repo, a.at, a.writer)
    text = front.prompt(read)
    if a.json:
        print(json.dumps({"prompt": text, "written": front.load(read) is not None}))
    else:
        print(text, end="")
    return 0


def _page(a: argparse.Namespace) -> int:
    """Draw the page."""
    read = _Read(a.repo, a.at, a.writer)
    out = Path(a.out) if a.out else read.store.root / PAGE["output"]
    if not a.out:
        read.store.write_text(PAGE["output"], page.render(read))
    else:
        outfile.write(out, page.render(read).encode("utf-8"), below=read.repo, ours=outfile.page)
    said = {"page": str(out.resolve()), "functions": len(read.items), "front": front.load(read) is not None}
    print(json.dumps(said) if a.json else f"page: {printable(said['page'])}")
    return 0


def _write(a: argparse.Namespace) -> int:
    """Have helpers write the waiting sentences, then the front page."""
    read = _Read(a.repo, a.at, a.writer)
    client = writers.find_client(read.repo)
    if not client:
        raise writers.no_client()
    model, middle = writers.models(a.small, a.middle)
    at_once = max(1, min(a.at_once, CLIENT["at_once"]))
    total = sum(len(read.waiting(b)) for b in read.batches)
    said = {"kept": 0}

    def progress(round_: int, asked: int, result: dict) -> None:
        said["kept"] += result["kept"]
        again = f", {len(result['again'])} asked once more" if result["again"] else ""
        print(
            f"helper done: kept {result['kept']} of {asked}{again}; {said['kept']} of {total}",
            file=sys.stderr,
        )

    print(f"writing {total} sentences, at most {at_once} helpers side by side", file=sys.stderr)
    spent, failures = writers.write(read, client, model, at_once, a.max_usd, progress)
    front_said = _write_front(a, client, middle, spent, failures)
    now = _counts(_Read(a.repo, a.at, a.writer))
    out = {**now, "front": front_said, "used": spent.said(), "helpers_failed": failures[:5]}
    if a.json:
        print(json.dumps(out))
    else:
        print(_function_line(now))
        print(f"front page: {front_said}")
        used = out["used"]
        price = f"${used['usd']:.2f} at list price" if not used["calls_without_price"] else "price unmeasured"
        print(
            f"used: {used['calls']} helpers, {price}, {used['tokens_in']:,} tokens in, {used['tokens_out']:,} out"
        )
        for why in failures[:3]:
            print(f"  a helper gave no answer: {printable(why)}")
    return 1 if now["waiting"] else 0


def _write_front(a: argparse.Namespace, client: str, middle: str, spent, failures: list) -> str:
    """The front page by one helper on the middle model, asked once more when nothing of it holds."""
    read = _Read(a.repo, a.at, a.writer)
    if any(x.state == "waiting" for x in read.items):
        return "not written: sentences are still waiting"
    if front.load(read):
        return "kept from before"
    if a.max_usd is not None and spent.usd >= a.max_usd:
        return "not written: the money limit is reached"
    with tempfile.TemporaryDirectory() as empty:
        for _ in range(2):
            try:
                reply = writers.ask(client, middle, front.prompt(read), empty)
            except writers.HelperFailed as exc:
                failures.append(str(exc))
                continue
            spent.add(reply)
            result = front.take(read, reply["result"])
            if result["kept"]:
                left = len(result["left_out"])
                return "written" + (f", {left} of its claims left out by the program" if left else "")
    return "not written"


_COMMANDS = {
    "plan": _plan,
    "next": _next,
    "take": _take,
    "state": _state,
    "front": _front,
    "page": _page,
    "write": _write,
}
