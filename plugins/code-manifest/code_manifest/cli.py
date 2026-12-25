"""The floor commands: changed, diff, source, launch, check, schema, save, show, usage, finish."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
from pathlib import Path

from . import __version__, check, folders, outfile, setup_host, span, whole
from .changes import Changes, InspectionError, inspect_range
from .cite import (
    check_flow,
    check_report,
    flow_hints,
    flow_notes,
    plain_location_problems,
    unchanged_steps,
    unchanged_warnings,
)
from .doors import doors, kinds_said, looked
from .earlier import MoveError, copied_count, just_started, mark_started, move_earlier
from .flow import without_whens
from .gitexe import GitMissing
from .ids import Store, assign_ids, git, read_source, resolve
from .impact import changed_functions, entry_identity, rule_citations, uncovered, unparsed_warnings
from .missed import unnamed
from .partial import left_out
from .render import (
    INDEX_PAGE,
    ReportError,
    fill,
    is_test_area,
    ordered_areas,
    plain_words_text,
    render_pages,
)
from .revs import inside, plain_range, quoted
from .schema_check import schema_errors
from .text import say
from .truth import mark, strip_floor_fields
from .words import scan

SCHEMA = json.loads((Path(__file__).parent / "report_schema.json").read_text(encoding="utf-8"))
OUTPUT_GITIGNORE = json.loads(
    (Path(__file__).parent / "data" / "output_gitignore.json").read_text(encoding="utf-8")
)["text"]
LAUNCH_INPUTS = ("repo", "range")
# What the turns of one run used, beside its report; save rewrites the report, never this.
USAGE_FILE = "usage.json"
FLOW_TRIES = json.loads((Path(__file__).parent / "data" / "flow.json").read_text(encoding="utf-8"))[
    "save_tries"
]
PLAIN_LIMITS = Path(__file__).parent / "data" / "plain_limits.json"
PLAIN_WORDS = Path(__file__).parent / "data" / "plain_words.json"
_SENTENCE = re.compile(r"[^.!?]+(?:[.!?]+|$)")
_RUN_OPERATION = re.compile(r"(run|exec|execute|spawn|start)s?\b", re.IGNORECASE)
# A program written out where a command is built: the first text of a list or a call.
_PROGRAM = re.compile(r"""[\[(]\s*["']([A-Za-z][\w.+-]*)(?=["'\s])""")
_EFFECT_OPERATIONS = set(
    json.loads((Path(__file__).parent / "data" / "effect_operations.json").read_text(encoding="utf-8"))
)
# A name or a word of a string; "cat-file" stays whole, so the target's "file" does not match it.
_NAME = re.compile(r"[^\W_]+(?:[-_.][^\W_]+)*")
_FILLER = {
    "a",
    "an",
    "the",
    "to",
    "of",
    "in",
    "on",
    "at",
    "by",
    "as",
    "and",
    "or",
    "with",
    "for",
    "from",
    "it",
    "its",
    "that",
}


def launch_prompt(repo: str, range_: str) -> str:
    """The whole explainer prompt, with only the repository and range as inputs."""
    prompt = fill("explainer_launch.txt", repo=repo, range=range_)
    if (written := quoted(repo)) != f'"{repo}"':  # a name a shell would read as more than a name
        head, gap, rest = prompt.partition("\n\n")
        prompt = head + "\n" + say("quoted_repo", path=written) + gap + rest
    return prompt.replace("__PLAIN_WORDS__", plain_words_text())


def _hand_over(repo: str, role: str, text: str, show: bool) -> None:
    """Print what a helper is given: two lines naming the file of the run folder that holds its instructions.

    With show, the instructions themselves, for a helper that cannot read a file.
    """
    if show:
        print(text, end="")
        return
    root = Path(repo).resolve()
    path = root / ".code-manifest" / "run" / f"order-{role}.md"
    outfile.write(path, text.encode("utf-8"), below=root, ours=outfile.order)
    # From inside the repository the path is given from the current folder, so no folder's name is in the call.
    here = Path.cwd().resolve()
    print(
        say("helper_call", role=role, path=os.path.relpath(path, here) if here.is_relative_to(root) else path)
    )


def folders_prompt(record: dict) -> str:
    """What the explainer prompt adds for two folders: where they are and what to call them."""
    quoted = {k: v if v.isprintable() else json.dumps(v) for k, v in record["paths"].items()}
    return fill(
        "folders_launch.txt",
        before_name=record["names"]["before"],
        after_name=record["names"]["after"],
        before_path=quoted["before"],
        after_path=quoted["after"],
    )


def _word_count(text: str) -> int:
    """Words in a prose field, split on whitespace."""
    return len(text.split())


def _labelled(value: object) -> str | None:
    """The text of a labelled prose field, or None when it is missing."""
    if isinstance(value, dict) and isinstance(value.get("text"), str):
        return value["text"]
    if isinstance(value, str):
        return value
    return None


def length_warnings(report: dict) -> list[str]:
    """Warnings for prose fields over the limits in plain_limits.json; never a refusal."""
    limits = json.loads(PLAIN_LIMITS.read_text(encoding="utf-8"))
    found: list[str] = []

    def check(title: str, field: str, text: str | None) -> None:
        if text is None or field not in limits:
            return
        count = _word_count(text)
        if count > limits[field]:
            found.append(say("warn_length", title=title, field=field, count=count))

    summary = report.get("summary")
    check(str(report.get("project") or "summary"), "summary", summary if isinstance(summary, str) else None)
    for rule in report.get("rules") or []:
        if not isinstance(rule, dict):
            continue
        title = str(rule.get("title") or "")
        check(title, "title", rule.get("title") if isinstance(rule.get("title"), str) else None)
        check(title, "explanation", _labelled(rule.get("explanation")))
        before = rule.get("before")
        if isinstance(before, dict):
            check(title, "before.explanation", _labelled(before.get("explanation")))
        check(title, "example", _labelled(rule.get("example")))
    return found


def _plain_limits() -> dict:
    """The current limits from plain_limits.json."""
    return json.loads(PLAIN_LIMITS.read_text(encoding="utf-8"))


def _code_terms() -> list[str]:
    """The code-side words from warn:true pairs in plain_words.json, splitting None/null."""
    pairs = json.loads(PLAIN_WORDS.read_text(encoding="utf-8"))
    terms: list[str] = []
    for item in pairs:
        if item.get("warn") is not True:
            continue
        terms.extend(part.strip() for part in str(item.get("code") or "").split("/") if part.strip())
    return terms


def _plain_prose(report: dict) -> list[tuple[str, str, str]]:
    """Prose fields the floor checks for code words and long sentences: title, field, text."""
    found: list[tuple[str, str, str]] = []
    summary = report.get("summary")
    if isinstance(summary, str):
        found.append((str(report.get("project") or "summary"), "summary", summary))
    for rule in report.get("rules") or []:
        if not isinstance(rule, dict):
            continue
        title = str(rule.get("title") or "")
        if isinstance(rule.get("title"), str):
            found.append((title, "title", rule["title"]))
        if text := _labelled(rule.get("explanation")):
            found.append((title, "explanation", text))
        before = rule.get("before")
        if isinstance(before, dict) and (text := _labelled(before.get("explanation"))):
            found.append((title, "before.explanation", text))
        if text := _labelled(rule.get("example")):
            found.append((title, "example", text))
    for section in report.get("sections") or []:
        if isinstance(section, dict) and isinstance(section.get("text"), str):
            heading = str(section.get("heading") or "section")
            found.append((heading, "text", section["text"]))
    return found


def code_word_warnings(report: dict) -> list[str]:
    """Warnings for prose that holds a warn:true code word from plain_words.json; never a refusal."""
    terms = _code_terms()
    if not terms:
        return []
    pattern = re.compile(r"\b(" + "|".join(re.escape(term) for term in terms) + r")\b")
    found: list[str] = []
    for title, field, text in _plain_prose(report):
        for match in pattern.finditer(text):
            found.append(say("warn_code_word", title=title, field=field, word=match.group(1)))
    return found


def sentence_warnings(report: dict) -> list[str]:
    """Warnings for a prose sentence over the sentence limit; never a refusal."""
    limit = _plain_limits().get("sentence")
    if not isinstance(limit, int):
        return []
    found: list[str] = []
    for title, field, text in _plain_prose(report):
        for sentence in _SENTENCE.findall(text):
            count = _word_count(sentence)
            if count > limit:
                found.append(say("warn_sentence", title=title, field=field, count=count))
    return found


def _names(text: str) -> set[str]:
    """The words of a text, lower case, with the parts of dotted and underscored names."""
    found = set(_NAME.findall(text.lower()))
    return found | {part for name in found for part in re.split(r"[._]", name)}


def command_warnings(report: dict, repo: str, base: str, head: str) -> list[str]:
    """Warnings for a run outcome whose target has no word of the cited lines; never a refusal."""
    found: list[str] = []
    for rule in report.get("rules") or []:
        for body, commit in ((rule, head), (rule.get("before") or {}, base)):
            for outcome in body.get("outcomes") or []:
                operation, target = outcome["operation"], outcome.get("target") or ""
                words = _names(target) - _FILLER
                cite = outcome["citation"]
                if not _RUN_OPERATION.match(operation.strip()) or not words:
                    continue
                lines = (read_source(repo, commit, cite["file"]) or "").splitlines()
                cited = "\n".join(lines[cite["start_line"] - 1 : cite.get("end_line", cite["start_line"])])
                # With no program written there, one chosen at run time or none, there is nothing to name.
                if _PROGRAM.search(cited) and not words & _names(cited):
                    found.append(say("warn_command", title=rule["title"], operation=operation, target=target))
    return found


def _effect(outcome: dict) -> tuple[str, str]:
    """An outcome's operation and target, whatever their case and spacing."""
    return tuple(" ".join(str(outcome.get(k) or "").split()).lower() for k in ("operation", "target"))


def diagram_warnings(report: dict) -> list[str]:
    """One warning naming the first function, not of a test, with a new effect and so a diagram to draw."""
    for area, rules in ordered_areas(report.get("rules") or []):
        if is_test_area(area):
            continue
        for rule in rules:
            if rule["status"] == "missing" or rule.get("behaviour") == "unchanged":
                continue
            old = {_effect(o) for o in (rule.get("before") or {}).get("outcomes") or []}
            for outcome in rule.get("outcomes") or []:
                key = _effect(outcome)
                if key[0] in _EFFECT_OPERATIONS and key not in old:
                    ident = entry_identity(rule)
                    return [say("warn_no_flow", name=ident[1] if ident else rule["title"])]
    return []


def input_problems(repo: str, range_: str) -> list[str]:
    """Reasons the launch inputs are refused: not a git repository, or a range that does not resolve."""
    if range_ != folders.RANGE and (not Path(repo).is_dir() or git(repo, "rev-parse", "--git-dir") is None):
        return [say("input_repo", repo=repo)]
    if range_ != folders.RANGE and not plain_range(range_):
        return [say("input_plain")]
    try:
        found = folders.locate(repo, range_)
    except folders.FolderError as exc:
        return [str(exc)]
    where, base, head, _ = span.commits(repo, range_) if found else (None, None, None, None)
    if not (base and head):
        return [say("input_range", range=range_)]
    if refused := left_out(where, base, head):
        return [refused]
    return []


def run_dir(repo: str) -> Path:
    """The one folder the floor writes: REPO/.code-manifest/run."""
    return Path(repo).resolve() / ".code-manifest" / "run"


def ensure_output_gitignore(manifest_dir: Path) -> None:
    """Write REPO/.code-manifest/.gitignore once so git status stays clear of the report folder.

    An existing file is left as it is. A symlink is left alone and is not followed.
    """
    path = Path(manifest_dir) / ".gitignore"
    if path.is_symlink() or path.exists():
        return
    data = OUTPUT_GITIGNORE.encode("utf-8")
    outfile.write(path, data, below=path.parents[1], ours=outfile.any_content)  # only when absent


def repo_of(run: Path) -> Path | None:
    """The repository whose run folder this is; None for any other folder."""
    return run.parents[1] if run.parts[-2:] == (".code-manifest", "run") else None


def out_problem(out: str, repo: str) -> str | None:
    """A reason `out` is not REPO/.code-manifest/run, with symlinks resolved; None when it is."""
    return (
        None
        if Path(out).resolve() == run_dir(repo)
        else say("out_outside", out=out, allowed=".code-manifest/run")
    )


def range_key(repo: str, range_: str) -> str:
    """The base..head commit ids a range names."""
    _, base, head, _ = span.commits(repo, range_)
    return f"{base}..{head}"


def start_run(repo: str, key: str, again: bool) -> bool:
    """Move an earlier run aside and mark this one started; False when the range was only just started.

    Notes go to stderr, apart from the prompt.
    """
    root = Path(repo).resolve()
    manifest = root / ".code-manifest"
    if not again and just_started(manifest, key):
        print(say("launch_running"), file=sys.stderr)
        return False
    if manifest.is_dir() and manifest.resolve() == manifest:
        ensure_output_gitignore(manifest)
    folder, left = move_earlier(manifest)
    with contextlib.suppress(OSError):  # without the folder only the second-start guard is lost
        ensure_output_gitignore(manifest)
    mark_started(manifest, key)
    if folder:  # not named: a host that joins stderr to stdout would put its path in the prompt
        print(say("launch_moved"), file=sys.stderr)
    if left:
        print(say("launch_left", count=left), file=sys.stderr)
    return True


def draft_problem(path: str, repo: str) -> str | None:
    """A reason a draft file is refused: not REPO/.code-manifest/run/draft-*.json after symlinks."""
    where = Path(path).resolve()
    ok = where.parent == run_dir(repo) and where.name.startswith("draft-") and where.suffix == ".json"
    return None if ok else say("draft_outside", path=path)


def schema_problems(report: dict) -> list[str]:
    """Schema violations of a report, one line each."""
    return [say("problem_schema", path=path, msg=msg) for path, msg in schema_errors(report, SCHEMA)]


LABELS = {"changed": "Changed", "new": "Added", "missing": "Removed"}


def counts(report: dict) -> list[dict]:
    """The count tiles: how many entries are changed, added or removed."""
    rules = report.get("rules") or []
    return [
        {"label": LABELS[s], "value": n} for s in LABELS if (n := sum(1 for r in rules if r["status"] == s))
    ]


def write_report(path: Path, report: dict, ours: outfile.Ours = outfile.report) -> None:
    """Write a file of the run folder as JSON in UTF-8 with LF line endings on every platform."""
    data = (json.dumps(report, indent=1) + "\n").encode("utf-8")
    outfile.write(path, data, below=repo_of(path.parent), ours=ours)
    if repo_of(path.parent):
        ensure_output_gitignore(path.parent.parent)


def flow_problems(report: dict, flow: object, repo: str, base: str, head: str) -> list[str]:
    """Every problem of a draft's flow: its schema, its words, then its steps."""
    if problems := schema_problems({**report, "flow": flow}):
        return problems
    assert isinstance(flow, dict)  # the schema has passed
    prose = {"trigger": flow["trigger"]}
    for side in ("before", "after"):
        prose[side] = [{"text": s["text"], "when": s.get("when")} for s in flow[side]]
    return scan({"flow": prose}) + check_flow(flow, report.get("rules") or [], repo, base, head)


def _failed_flow_tries(path: Path, range_: str) -> tuple[int, bool]:
    """How many saves of this range asked for another try, and whether any failed a check."""
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        return int(stored.get(range_, 0)), bool(stored.get("refused"))
    except (OSError, ValueError, AttributeError, TypeError):
        return 0, False


def _strings(value: object, path: str) -> list[tuple[str, str]]:
    """Every text of a draft with where it stands; a citation's own commit is not text."""
    if isinstance(value, str):
        return [(path, value)]
    if isinstance(value, dict):
        return [t for k, v in value.items() if k != "commit" for t in _strings(v, f"{path}.{k}")]
    if isinstance(value, list):
        return [t for n, v in enumerate(value) for t in _strings(v, f"{path}[{n}]")]
    return []


def _drop_links(value: object) -> None:
    """A folder comparison has no web page of a commit: no citation keeps a link."""
    if isinstance(value, dict):
        if "file" in value:
            value.pop("url", None)
        for part in value.values():
            _drop_links(part)
    elif isinstance(value, list):
        for part in value:
            _drop_links(part)


def folder_problems(report: dict, record: dict, where: str, base: str, head: str) -> list[str]:
    """Texts that would show a store id as a revision, or a compared folder's place on this computer.

    A place that the compared code itself holds is a fact about the code, and is free to say.
    """
    ids = {sha[:7]: record["names"][side] for sha, side in ((base, "before"), (head, "after"))}
    places = set(record["paths"].values())
    places |= {p.replace("\\", "/") for p in places}
    places = {p for p in places if git(where, "grep", "-q", "-w", "-F", "-e", p, base, head) is None}
    # A whole folder name only: /a/v1 does not match /a/v10.
    at_place = re.compile("(?:" + "|".join(map(re.escape, sorted(places))) + r")(?![\w-])")
    found = []
    for path, text in _strings(report, "draft"):
        for short, name in ids.items():
            if re.search(r"(?<![0-9A-Za-z])" + short + r"[0-9a-f]*(?![0-9A-Za-z])", text):
                found.append(say("problem_folder_id", path=path, name=name))
        if places and at_place.search(text):
            found.append(say("problem_folder_path", path=path))
    return found


def save(out: str, draft: dict, repo: str, range_: str) -> int:
    """Check a draft report and write report.json into out; 1 when a check fails."""
    if bad := out_problem(out, repo) or ("\n".join(input_problems(repo, range_)) or None):
        print(bad, file=sys.stderr)
        return 1
    out = str(run_dir(repo))
    where, base, head, counted = span.commits(repo, range_)
    record = folders.info(where) if isinstance(where, Store) else None
    pinned = base + ".." + head
    report = assign_ids(draft)
    strip_floor_fields(report)
    if record:
        report.pop("repo", None)
        _drop_links(report)
    if not any(sec.get("type") == "functions" for sec in report.get("sections") or []):
        report["sections"] = [
            {"type": "functions", "heading": "Changed code"},
            *(report.get("sections") or []),
        ]
    changes = inspect_range(where, base, head)
    old_names_cited(report, changes.renamed)
    flow = report.pop("flow", None)
    report.pop("flow_omitted", None)
    report.pop("flow_notes", None)
    report.pop("doors", None)
    flow = without_whens(flow)
    shaped = not schema_problems(report)
    problems = (
        schema_problems(report)
        + scan(report)
        + check_report(report, where, base, head, changes.regions)
        + plain_location_problems(report)
    )
    if record:
        own = {k: v for k, v in report.items() if k not in ("run", "rules")}
        rules = [{k: v for k, v in r.items() if k != "id"} for r in report.get("rules") or []]
        problems += folder_problems({**own, "rules": rules, "flow": flow}, record, where, base, head)
    flow_found = flow_problems(report, flow, where, base, head) if flow is not None and shaped else []
    marked, hints = [], []
    if flow is not None and shaped and not schema_problems({**report, "flow": flow}):
        # Warnings only: they ask for another try but never cost the report its diagram.
        marked = unchanged_warnings(flow, unchanged_steps(flow, where, base, head, changes))
        hints = flow_hints(flow)
    tries_file, key = Path(out) / "flow-tries.json", base + ".." + head
    failed, refused = _failed_flow_tries(tries_file, key)
    retry = bool(flow_found or marked) and failed + 1 < FLOW_TRIES
    if not problems:
        mark(report, where, base, head, changes)
        # A diagram that fails, or is withdrawn after failing, never holds the report back.
        if flow_found or (flow is None and refused):
            report["flow_omitted"] = True
        elif flow is not None:
            report["flow"] = flow
            if notes := flow_notes(flow, report.get("rules") or [], where, base, head, changes):
                report["flow_notes"] = notes
        report["counts"] = counts(report)
        report["doors"] = doors(where, base, head, changes)
        # The run block always names the real git range; a draft's id, base and head are not kept.
        run = {"id": base[:7] + ".." + head[:7], "base": base, "head": head, "version": __version__}
        if record:
            # The ids stay for the checks; the names are what a person reads.
            run["id"] = record["names"]["before"] + ".." + record["names"]["after"]
            run["folders"] = folders.run_record(record)
        if used := _used(Path(out)):
            run["usage"] = used
        report["run"] = run
        run.update(_told(report, repo, range_, where, changes, counted))
        # Only Git can tell us what was excluded from this range.
        if rows := changes.not_explained():
            run["skipped"] = rows
        else:
            run.pop("skipped", None)
    for p in problems + flow_found + marked + hints:
        print(p, file=sys.stderr)
    functions = changed_functions(where, pinned, changes)
    extra = []
    if shaped:
        extra = command_warnings(report, where, base, head)
        # A diagram that was tried and withdrawn has had its own message.
        if flow is None and not failed:
            extra += diagram_warnings(report)
        if not problems and (copied := copied_count(report, Path(out).resolve().parent, base, head)):
            report["run"]["copied"] = copied
            extra.append(say("warn_copied", **copied))
    for w in (
        changes.warnings()
        + uncovered(report, functions, changes.regions)
        + unparsed_warnings(where, pinned, changes)
        + length_warnings(report)
        + code_word_warnings(report)
        + sentence_warnings(report)
        + extra
    ):
        print(w, file=sys.stderr)
    if problems:
        return 1
    write_report(Path(out) / "report.json", report)
    with contextlib.suppress(OSError, check.CheckError):  # without it only a later check is refused
        check.write_range(Path(out), range_, base, head)
    if retry:
        state = {key: failed + 1, "refused": refused or bool(flow_found)}
        data = (json.dumps(state) + "\n").encode("utf-8")
        outfile.write(tries_file, data, below=repo, ours=outfile.record())
    else:
        outfile.remove(tries_file, below=repo, ours=outfile.record())
    run = report["run"]
    if "none_explained" in run:
        print(run["none_explained"])
    else:
        explained = "entries explained" if changes.regions else "functions explained"
        print(len(report.get("rules") or []), explained)
    for key in ("counted", "uncommitted_said"):
        if key in run:
            print(run[key])
    rows = (report.get("run") or {}).get("skipped") or []
    print(doors_line(report["doors"], len({item["file"] for item in rows if "kind" not in item})))
    status = show(out)
    if retry:
        asked = "flow_retry" if flow_found else "flow_retry_marked"
        print(say(asked, n=failed + 1, tries=FLOW_TRIES), file=sys.stderr)
        return 1
    if flow_found:
        print(say("flow_dropped"), file=sys.stderr)
    return status


def _told(report: dict, repo: str, range_: str, where: str, changes: Changes, counted: str | None) -> dict:
    """What the page says of the range beside the entries, as fields of the run block."""
    out: dict = {"counted": counted} if counted else {}
    if changes.renamed:
        out["renamed"] = [
            {"from": old, "to": new, "changed": new in changes.edited}
            for new, old in sorted(changes.renamed.items())
        ]
    if not isinstance(where, Store) and (count := span.uncommitted(where)):
        out["uncommitted"] = count
        out["uncommitted_said"] = say("uncommitted_one") if count == 1 else say("uncommitted", count=count)
    if not report.get("rules"):
        out["none_explained"] = say("none_explained", why=_why_none(repo, range_, changes))
    return out


def _why_none(repo: str, range_: str, changes: Changes) -> str:
    """Why a report explains nothing."""
    if range_ != folders.RANGE and (why := span.same_commit(repo, range_)):
        return why
    if changes.regions or changes.python:
        return say("none_no_entry")
    if changes.renamed and not changes.edited and not changes.skipped:
        return say("none_renames")
    return say("none_listed")


def old_names_cited(report: dict, renamed: dict[str, str]) -> None:
    """What a renamed file did before stands under its old name: a citation that gives the new one is set
    right."""
    before = [c for rule in report.get("rules") or [] for _, c, _, was in rule_citations(rule) if was]
    flow = report.get("flow")
    steps = flow.get("before") if isinstance(flow, dict) else None
    before += [s.get("citation") for s in steps if isinstance(s, dict)] if isinstance(steps, list) else []
    for cite in before:
        if isinstance(cite, dict) and isinstance(cite.get("file"), str) and cite["file"] in renamed:
            cite["file"] = renamed[cite["file"]]


def doors_line(found: dict, skipped: int = 0) -> str:
    """One line that says how much the change opens or closes, and what the page's box says of the rest."""
    moves = [d["move"] for d in found["found"]]
    much = looked(found, skipped)
    if moves:
        line = say("doors_some", new=moves.count("new"), gone=moves.count("gone"))
    elif much == "all":
        line = say("doors_none")
    elif kinds := found.get("unscanned"):
        line = say("doors_unread_line" if much == "unread" else "doors_partly_line", kinds=kinds_said(kinds))
    else:
        line = say("doors_unread_bare" if much == "unread" else "doors_partly_bare")
    if names := found.get("in_tests"):
        line += " " + say("doors_in_tests", files=", ".join(names[:3]))
    return line


def schema_text() -> str:
    """The report schema and, when the plugin folder has it, its docs."""
    docs = Path(__file__).parent.parent / "docs" / "report-schema.md"
    text = json.dumps(SCHEMA, indent=1)
    return text + ("\n\n" + docs.read_text(encoding="utf-8") if docs.is_file() else "")


def show(out: str) -> int:
    """Render the saved report.json to the INDEX_PAGE beside it, and a page per file when it is large."""
    run = Path(os.path.abspath(out))
    repo = repo_of(run)
    try:
        report = json.loads((run / "report.json").read_text(encoding="utf-8"))
        if isinstance(report, dict):
            check.mark_rewritten(run, report)
        pages = render_pages(report)
        for old in run.glob("code-manifest-report-*.html"):  # file pages left by an earlier, larger run
            if old.name not in pages:
                outfile.remove(old, below=repo, ours=outfile.page)
        for name, page in pages.items():
            outfile.write(run / name, page.encode("utf-8"), below=repo, ours=outfile.page)
        if repo:
            ensure_output_gitignore(run.parent)
    except (OSError, ReportError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(INDEX_PAGE + (f" and {len(pages) - 1} file pages" if len(pages) > 1 else ""), "written")
    return 0


def _used(out: Path) -> dict:
    """What the turns so far used; nothing when no turn was recorded."""
    try:
        found = json.loads((out / USAGE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    fits = not schema_errors(found, SCHEMA["properties"]["run"]["properties"]["usage"])
    return found if fits else {}


def usage(out: str, measured: dict) -> int:
    """Record the explainer's own use in report.json and render the pages again."""
    run_at = Path(os.path.abspath(out))
    if repo_of(run_at) and check.tracked(run_at):
        print(say("report_tracked"), file=sys.stderr)
        return 1
    path = run_at / "report.json"
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    run = report.setdefault("run", {"id": "unmeasured"})
    given = {k: v for k, v in measured.items() if v is not None}
    if prior := _used(Path(out)):
        # Every turn is added up; a figure one turn did not give is left out, not understated.
        given = {k: prior[k] + v for k, v in given.items() if k in prior} | {
            "turns": prior.get("turns", 1) + 1
        }
    run["usage"] = given
    if problems := schema_problems(report):
        print("\n".join(problems), file=sys.stderr)
        return 1
    write_report(path, report)
    write_report(run_at / USAGE_FILE, given, outfile.record())
    return show(out)


def _numbers(version: str) -> tuple[int, ...]:
    """A version such as 0.4.22 as numbers, so that 0.4.9 comes before 0.4.22."""
    return tuple(int(part) for part in version.split("."))


def _own_path() -> str:
    """Where this command lies, as a person would find it."""
    path = Path(os.path.abspath(sys.argv[0]))
    if path.name == "run_floor.py":  # started by a launcher in the plugin's bin folder
        return str(path.with_name("code-manifest"))
    exe = Path(f"{path}.exe")  # pip's command on Windows drops the ending from its own name
    return str(exe if exe.is_file() else path)


def _two_versions(skill: tuple[int, ...] | None) -> str | None:
    """The alert when the skill and this command are two versions; None when they are one."""
    if skill is None or skill == _numbers(__version__):
        return None
    key = "version_older" if skill > _numbers(__version__) else "version_newer"
    return say(key, have=__version__, skill=".".join(map(str, skill)), path=_own_path())


def main(argv: list[str] | None = None) -> int:
    """Run one floor command."""
    for stream in (sys.stdout, sys.stderr):  # a Windows console may not be UTF-8
        getattr(stream, "reconfigure", lambda **_: None)(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="code-manifest")
    ap.add_argument("--version", action="version", version=f"code-manifest {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("changed", help="list changed functions and regions")
    p.add_argument("repo")
    p.add_argument("range")
    p = sub.add_parser("launch", help="print the explainer prompt")
    repo, range_ = LAUNCH_INPUTS
    p.add_argument("--" + repo, required=True)
    given = p.add_mutually_exclusive_group(required=True)
    given.add_argument("--" + range_)
    given.add_argument("--before", help="a folder holding the old version, in place of --range")
    p.add_argument("--after", help="a folder holding the new version")
    for side in folders.SIDES:
        p.add_argument("--" + side + "-name", help="the name to show for it")
    start = p.add_mutually_exclusive_group()
    start.add_argument(
        "--continue",
        action="store_true",
        dest="keep",
        help="keep the run folder instead of moving the earlier run aside",
    )
    start.add_argument("--again", action="store_true", help="start over a range that was just started")
    # A skill of 0.4.19 or earlier, still running, asks for this; it goes after 0.4.20.
    p = sub.add_parser("reader-prompt", help="say that this step is gone")
    p.add_argument("--repo")
    p.add_argument("--round")
    p = sub.add_parser("check", help="when a person asks to check the saved report: print the prompt")
    p.add_argument("--repo", required=True)
    p.add_argument("--range", help="the range the person named; refused when the report is of another one")
    step = p.add_mutually_exclusive_group()
    step.add_argument("--fix", action="store_true", help="print the explainer prompt that takes the notes")
    step.add_argument("--done", action="store_true", help="say whether the report changed")
    step.add_argument("--undo", action="store_true", help="put back the report from before the check")
    step.add_argument(
        "--notes",
        action="store_true",
        dest="take_notes",
        help="keep the checker's verdict, read from standard input",
    )
    step.add_argument("--result", action="store_true", help="say how many notes the checker left")
    p.add_argument(
        "--from",
        dest="reply",
        help="with --notes: read the verdict from this file of the run folder, not standard input",
    )
    for name in ("launch", "check"):  # the commands a skill starts with
        sub.choices[name].add_argument("--skill-version", type=_numbers, help="the version of the skill")
        sub.choices[name].add_argument(
            "--other-version-ok",
            action="store_true",
            help="run although the skill is another version; only after the person said so",
        )
    for name in ("launch", "check"):
        sub.choices[name].add_argument(
            "--print",
            action="store_true",
            help="print the helper's instructions themselves, for a helper that cannot read a file",
        )
    p = sub.add_parser("diff", help="print the range's diff of eligible text files")
    p.add_argument("repo")
    p.add_argument("range")
    p = sub.add_parser("source", help="print a file at a revision, with line numbers")
    p.add_argument("repo")
    p.add_argument("rev")
    p.add_argument("file", help="the file; write -- before a name that starts with -")
    if any(word.startswith("-") for word in (sys.argv[1:] if argv is None else argv)):
        p.error = lambda message, usual=p.error: usual(f"{message}. {say('source_dashes')}")
    sub.add_parser("schema", help="print the report schema and its docs")
    p = sub.add_parser("save", help="check a draft report.json and save it")
    p.add_argument("out")
    p.add_argument("--repo", required=True)
    p.add_argument("--range", required=True)
    p.add_argument("--from", dest="source", required=True, help="the draft, a draft-*.json in the run folder")
    p = sub.add_parser("show", help="draw the pages of the saved report again")
    p.add_argument("out")
    p.add_argument("--tracked", action="store_true", help="draw a report that git keeps with the project")
    p = sub.add_parser("usage", help="record the explainer's token use, tool calls, time and cost")
    p.add_argument("out")
    p.add_argument("--total-tokens", type=int, dest="total_tokens")
    p.add_argument("--tool-uses", type=int, dest="tool_uses")
    p.add_argument("--duration-ms", type=int, dest="duration_ms")
    p.add_argument("--cost-usd", type=float, dest="cost_usd")
    p = sub.add_parser("finish", help="remove the copy of two compared folders")
    p.add_argument("--repo", required=True)
    setup_host.add_parser(sub)
    whole.add_parser(sub)
    try:
        return _dispatch(ap.parse_args(argv))
    except (InspectionError, folders.FolderError, GitMissing, check.CheckError, outfile.OutputError) as exc:
        print(exc, file=sys.stderr)
        return 1


def _launch(a: argparse.Namespace) -> int:
    """Print the explainer prompt, after making the store when two folders were given."""
    two = a.before is not None
    named = a.before_name is not None or a.after_name is not None
    alone = not two and (a.after is not None or named)
    if alone or (two and (a.after is None or a.keep)):
        print(say("input_launch"), file=sys.stderr)
        return 1
    made, range_ = None, a.range
    if two:
        made, record = folders.build(a.repo, a.before, a.after, (a.before_name, a.after_name))
        if made is None:
            folders.clear(a.repo)
            print(say("folders_same_content", **record["names"]), file=sys.stderr)
            return 1
        range_ = folders.RANGE
    elif bad := input_problems(a.repo, range_):
        print("\n".join(bad), file=sys.stderr)
        return 1
    try:
        if not a.keep:
            key = folders.key(made) if made else range_key(a.repo, range_)
            if not start_run(a.repo, key, a.again):
                return 1
        if made:
            folders.use(a.repo, made)
    except MoveError as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        if made and made.exists():
            folders.remove(made)
    if range_ != folders.RANGE and not a.keep:
        with contextlib.suppress(OSError, folders.FolderError):
            folders.clear(a.repo)  # a folder comparison that was never finished
    added = _folders_part(a.repo) if range_ == folders.RANGE else ""
    _hand_over(a.repo, "explainer", launch_prompt(a.repo, range_) + added, a.print)
    return 0


def _check(a: argparse.Namespace) -> int:
    """The steps of a check a person asked for; only --done and --undo take a report gone stale."""
    run = run_dir(a.repo)
    if a.take_notes:
        check.take_notes(
            run, check.reply(run, a.reply) if a.reply else sys.stdin.buffer.read(check.NOTES_BYTES + 1)
        )
        print(say("notes_saved"))
        return 0
    if a.result:
        print(say("notes_count", count=len(check.notes(run))))
        return 0
    if a.done:
        print(say("check_changed" if check.changed(run) else "check_unchanged"))
        return 0
    if a.undo:
        check.undo(run)
        return show(str(run))
    if a.fix:
        check.restore(run)
    range_, base, head = check.saved(a.repo, run, a.range)
    if bad := input_problems(a.repo, range_):
        print("\n".join(bad), file=sys.stderr)
        return 1
    if a.fix:
        _hand_over(a.repo, "explainer", launch_prompt(a.repo, range_) + check.fix_lines(a.repo, run), a.print)
    else:
        _hand_over(a.repo, "checker", check.prompt(a.repo, run, base, head), a.print)
    return 0


def _folders_part(repo: str) -> str:
    """The folder part of the instructions; what was read and left out goes to stderr."""
    record = folders.info(folders.locate(repo, folders.RANGE)[0])
    kept = folders.run_record(record)
    print(
        say(
            "folders_counts",
            before=kept["read"]["before"],
            after=kept["read"]["after"],
            before_name=kept["before"],
            after_name=kept["after"],
            links=kept["left_out"]["links"],
            others=kept["left_out"]["other"],
            control=kept["left_out"]["control_folders"],
        ),
        file=sys.stderr,
    )
    return folders_prompt(record)


def _inspect(a: argparse.Namespace) -> int:
    """The changed and diff commands."""
    if bad := input_problems(a.repo, a.range):
        raise InspectionError("\n".join(bad))
    where, base, head, counted = span.commits(a.repo, a.range)
    changes = inspect_range(where, base, head, show_diff=a.cmd == "diff")
    for warning in ([counted] if counted else []) + changes.warnings():
        print(warning, file=sys.stderr)
    if a.cmd == "diff":
        print(changes.patch, end="")
        return 0
    shas = {"base": base, "head": head}
    range_ = base + ".." + head
    functions = changed_functions(where, range_, changes)
    found = {**shas, "functions": functions, "regions": changes.regions, "skipped": changes.skipped}
    if changes.renamed:
        found["renamed"] = changes.renamed
    # What save would call not explained whatever the entries say of the functions: an empty report names it.
    outside = [
        {"file": item["file"], "change": item["change"], "at": item["at"]}
        for item in unnamed({}, where, base, head, changes)
        if not item["name"] and item["file"] in changes.python
    ]
    if outside:
        found["outside_functions"] = outside
    print(json.dumps(found, indent=1))
    for w in unparsed_warnings(where, range_, changes):
        print(w, file=sys.stderr)
    return 0


def _dispatch(a: argparse.Namespace) -> int:
    # Before anything is read or written: the person decides whether this version runs.
    alert = _two_versions(getattr(a, "skill_version", None))
    if alert and not a.other_version_ok:
        print(alert, file=sys.stderr)
        return 1
    if a.cmd == "whole":
        return whole.run(a)
    if a.cmd in ("changed", "diff"):
        return _inspect(a)
    elif a.cmd == "source":
        where, rev = folders.locate_rev(a.repo, a.rev)
        commit = resolve(where, rev) if rev else None
        if rev and not commit:
            raise InspectionError(say("input_rev"))
        if not rev and inside(where, a.file) is None:
            raise InspectionError(say("input_file", file=a.file))
        text = read_source(where, commit, a.file)
        if text is None and commit and (refused := left_out(where, commit)):
            raise InspectionError(refused)
        text = text or ""
        print("".join(str(n) + "\t" + line + "\n" for n, line in enumerate(text.splitlines(), 1)), end="")
    elif a.cmd == "launch":
        return _launch(a)
    elif a.cmd == "check":
        return _check(a)
    elif a.cmd == "finish":
        if folders.clear(a.repo):
            print(say("folders_removed"))
    elif a.cmd == "reader-prompt":
        print(say("reader_gone"))
    elif a.cmd == "schema":
        print(schema_text())
    elif a.cmd == "save":
        if bad := draft_problem(a.source, a.repo):
            print(bad, file=sys.stderr)
            return 1
        try:
            draft = json.loads(Path(a.source).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            reason = exc.strerror if isinstance(exc, OSError) else " ".join(str(exc).split())
            print(say("draft_unreadable", path=a.source, reason=reason), file=sys.stderr)
            return 1
        return save(a.out, draft, a.repo, a.range)
    elif a.cmd == "setup":
        return setup_host.run(a)
    elif a.cmd == "usage":
        keys = ("total_tokens", "tool_uses", "duration_ms", "cost_usd")
        return usage(a.out, {k: getattr(a, k) for k in keys})
    else:
        run = Path(os.path.abspath(a.out))
        if not a.tracked and repo_of(run) and check.tracked(run):
            print(say("report_tracked"), file=sys.stderr)
            return 1
        return show(a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
