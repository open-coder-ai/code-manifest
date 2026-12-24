"""Tests for the renderer: the sample page, escaping, links, and the schema."""

import ast
import json
import os
import re
import subprocess
from pathlib import Path

import jsonschema
import pytest
from bs4 import BeautifulSoup

from code_manifest import __version__
from code_manifest.render import ReportError, fill, main, render, safe_href

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "code-manifest"
SCHEMA = json.loads((PLUGIN / "code_manifest" / "report_schema.json").read_text(encoding="utf-8"))
EVIL = "<script>alert(1)</script> \"q\" 's' & <img src=x onerror=alert(2)>"
CITE = {"file": "m.py", "function": "f", "start_line": 3, "end_line": 4, "commit": "abc1234"}


def load() -> dict:
    """The sample explanation fixture."""
    return json.loads((ROOT / "tests" / "fixtures" / "explain.report.json").read_text(encoding="utf-8"))


def minimal() -> dict:
    """The least a report needs, with one function."""
    return {
        "schema_version": "1",
        "kind": "explain",
        "project": "demo",
        "summary": "does a thing",
        "rules": [
            {
                "id": "R-1",
                "title": "t",
                "status": "changed",
                "entry_point": "f (m.py)",
                "explanation": {"text": "does a thing"},
            }
        ],
        "sections": [{"type": "functions", "heading": "Changed functions"}],
    }


def soup_of(html: str) -> BeautifulSoup:
    """Parse HTML."""
    return BeautifulSoup(html, "html.parser")


def test_version():
    """Version."""
    assert __version__ == "0.4.24"


def masked(page: str) -> str:
    """The page with the foot's version line blanked, so a release does not redraw the sample page."""
    line = r"<div>Made by Code manifest [^<]*</div>"
    assert len(re.findall(line, page)) == 1
    return re.sub(line, "<div>Made by Code manifest</div>", page)


def test_fixture_matches_schema_and_the_sample_page():
    """The fixture is valid and the sample page in ui/ is exactly what the renderer makes from it."""
    jsonschema.validate(load(), SCHEMA)
    assert masked(render(load())) == masked((ROOT / "ui" / "index.html").read_text(encoding="utf-8"))


def test_sample_page_says_what_the_change_does_without_a_verdict():
    """The page has the summary, before and now, the quoted conditions and a link; no verdict or decision words."""
    html = render(load())
    soup = soup_of(html)
    assert soup.find("span", class_="sline").get_text().startswith("Refunds subtract store credit")
    for needle in (
        ">Before</h3>",
        'Now<span class="sr">.</span>',
        "order.store_credit_used &gt; 0",
        "Added",
        "Removed",
        "refunds.log",
    ):
        assert needle in html, needle
    for gone in (
        "vtag",
        "vbox",
        "Hold",
        "Block",
        "Approved",
        "need your decision",
        "Needs decision",
        "approve",
    ):
        assert gone not in html, gone
    assert soup.find("a", class_="cite")["href"].startswith(
        "https://github.example/ledgerlite/ledgerlite/blob/"
    )


def test_a_changed_report_changes_the_page():
    """Editing the fixture's text shows in the page."""
    r = load()
    r["rules"][0]["explanation"]["text"] = "Different words."
    assert "Different words." in render(r) and "Different words." not in render(load())


def test_minimal_report_renders_and_groups_by_file():
    """A minimal report renders; a function is grouped under its file taken from the entry point."""
    jsonschema.validate(minimal(), SCHEMA)
    soup = soup_of(render(minimal()))
    assert soup.select_one(".toc h2").get_text() == "m.py"
    assert soup.find("span", class_="sline").get_text() == "does a thing"
    assert "None" not in soup.get_text() and "{" not in soup.get_text()


def hostile() -> dict:
    """A report with hostile text in every field."""
    r = minimal()
    r["summary"] = EVIL
    r["note"] = [EVIL, {"code": EVIL}, {"b": EVIL}, {"link": {"href": "JavaScript:alert(4)", "text": EVIL}}]
    r["page"] = {"title": EVIL, "description": EVIL, "word": EVIL, "tbar_left": EVIL, "tbar_right": EVIL}
    r["counts"] = [{"label": EVIL, "value": EVIL}]
    r["repo"] = {"url_template": "https://h.example/{commit}/{file}#{lines}"}
    r["rules"][0].update(
        title=EVIL,
        status_label=EVIL,
        area=EVIL,
        entry_point=EVIL,
        explanation={"label": EVIL, "text": EVIL},
        example={"label": EVIL, "text": EVIL},
        decisions=[
            {
                "mode": EVIL,
                "condition": EVIL,
                "effect": EVIL,
                "citation": {**CITE, "file": EVIL, "function": EVIL},
            }
        ],
        outcomes=[{"operation": EVIL, "target": EVIL, "citation": {**CITE, "url": "javascript:alert(1)"}}],
        before={
            "explanation": {"text": EVIL},
            "decisions": [{"mode": "none", "condition": EVIL, "citation": CITE}],
        },
    )
    r["sections"] += [
        {"type": "text", "heading": EVIL, "text": [EVIL, {"cite": {**CITE, "file": EVIL}}]},
        {
            "type": "table",
            "heading": EVIL,
            "columns": [EVIL],
            "rows": [[EVIL], [[{"tag": {"label": EVIL, "kind": "new"}}]]],
        },
    ]
    r["rail"] = [{"heading": EVIL, "blocks": [{"p": EVIL}, {"facts": [[EVIL, EVIL]]}]}]
    r["footer"] = [EVIL]
    return r


def test_code_text_is_escaped_everywhere():
    """No script or event handler from the report becomes markup, and the text reads back as it was."""
    html = render(hostile())
    soup = soup_of(html)
    assert not soup.find("script") and not soup.find("img")
    assert not [t for t in soup.find_all(True) if any(a.lower().startswith("on") for a in t.attrs)]
    assert "javascript:" not in " ".join(a["href"] for a in soup.find_all("a", href=True)).lower()
    assert soup.find("span", class_="sline").get_text() == EVIL


def test_quotes_cannot_break_out_of_an_attribute():
    """A quote in a file, commit or link is escaped inside the attribute."""
    r = minimal()
    r["rules"][0]["decisions"] = [
        {"mode": "none", "condition": "c", "citation": {**CITE, "url": 'https://h.example/a" onmouseover="x'}}
    ]
    soup = soup_of(render(r))
    cite = soup.find("a", class_="cite")
    assert not any(a.lower().startswith("on") for a in cite.attrs) and cite["href"].startswith(
        "https://h.example/a"
    )


def test_template_url_encodes_file_and_commit():
    """The link template url-encodes file and commit."""
    r = minimal()
    r["repo"] = {"url_template": "https://h.example/blob/{commit}/{file}#{lines}"}
    r["rules"][0]["decisions"] = [
        {"mode": "none", "condition": "c", "citation": {**CITE, "file": "a b/<c>.py", "commit": "9c41e2a"}}
    ]
    assert (
        soup_of(render(r)).find("a", class_="cite")["href"]
        == "https://h.example/blob/9c41e2a/a%20b/%3Cc%3E.py#L3-L4"
    )


@pytest.mark.parametrize(
    ("href", "ok"),
    [
        ("https://h.example/a#L1", True),
        ("http://h.example/", True),
        ("#F-01", True),
        ("page.html", True),
        ("javascript:alert(1)", False),
        ("JaVaScRiPt:alert(1)", False),
        ("data:text/html,<b>", False),
        ("vbscript:x", False),
        ("\\\\evil.example", False),
        ("/\\evil.example", False),
        ("//evil.example/x", False),
        ("https:///nohost", False),
        (" javascript:alert(1)", False),
        ("java\nscript:alert(1)", False),
        ("", False),
        (None, False),
    ],
)
def test_safe_href(href, ok):
    """Only http(s) links, fragments and relative paths are links."""
    assert (safe_href(href) is not None) is ok
    assert (
        safe_href("  https://h.example/a") == "https://h.example/a" and safe_href("  //evil.example") is None
    )


def test_unsafe_links_render_as_text_not_links():
    """A javascript: link in the note shows its text and no anchor."""
    r = minimal()
    r["note"] = [{"link": {"href": "javascript:alert(1)", "text": "click"}}]
    soup = soup_of(render(r))
    assert "click" in soup.get_text() and not [
        a for a in soup.find_all("a") if "javascript" in a.get("href", "")
    ]


@pytest.mark.parametrize("bad", ["Block", "x y", 'a"b', "", None])
def test_kind_values_cannot_inject_classes(bad):
    """A tag kind that is not a safe class suffix is refused."""
    r = minimal()
    r["note"] = [{"tag": {"label": "l", "kind": bad}}]
    with pytest.raises(ReportError):
        render(r)


def test_unknown_values_are_refused():
    """Unknown status, section type and duplicate ids are refused."""
    for edit in (
        lambda r: r["rules"][0].update(status="approved"),
        lambda r: r["sections"].append({"type": "findings", "heading": "x"}),
        lambda r: r["rules"].append(dict(r["rules"][0])),
    ):
        r = minimal()
        edit(r)
        with pytest.raises(ReportError):
            render(r)


def test_schema_accepts_good_and_rejects_old_design_fields():
    """The schema takes the explanation shape and refuses a verdict, approvals and an uncommitted citation."""
    jsonschema.validate(minimal(), SCHEMA)
    for edit in (
        lambda r: r.update(verdict={"level": "pass"}),
        lambda r: r.update(approvals={}),
        lambda r: r["rules"][0].update(status="approved"),
        lambda r: r["rules"][0].update(trail=[]),
        lambda r: r["rules"][0].update(
            decisions=[{"mode": "none", "condition": "c", "citation": {"file": "a", "start_line": 1}}]
        ),
        lambda r: r["sections"].append({"type": "findings", "heading": "x", "findings": []}),
        lambda r: r.update(kind="review"),
    ):
        r = minimal()
        edit(r)
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(r, SCHEMA)


def test_fill_is_single_pass_and_strict():
    """Fill is single pass and strict."""
    assert fill("tag.html", kind="x", label="__KIND__") == '<span class="tg g-x">__KIND__</span>'
    with pytest.raises(ReportError):
        fill("tag.html", kind="x")


def test_templates_use_tokens_not_format_fields():
    """Templates use tokens, never braces."""
    for path in (PLUGIN / "code_manifest" / "templates").glob("*.html"):
        text = path.read_text(encoding="utf-8")
        assert "{{" not in text and not re.search(r"\{[a-z_]+\}", text), path.name


def test_no_html_is_built_in_python():
    """HTML lives in templates: no f-string in render.py contains a tag."""
    tree = ast.parse((PLUGIN / "code_manifest" / "render.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(p.value for p in node.values if isinstance(p, ast.Constant))
            assert "<" not in text, text


def test_every_template_is_used_and_nothing_old_remains():
    """No template file is unused, and no old-design name is left in the renderer, templates or styles."""
    code = (PLUGIN / "code_manifest" / "render.py").read_text(encoding="utf-8")
    for path in (PLUGIN / "code_manifest" / "templates").glob("*.html"):
        assert (
            path.name in code
            or path.name == "page.html"
            or path.name
            in "".join(p.read_text(encoding="utf-8") for p in (PLUGIN / "code_manifest").rglob("*.py"))
        ), path.name
    old = (
        "approved",
        "approval",
        "bug_as_feature",
        "finding",
        "verdict",
        "trail",
        "intent",
        "download",
        ".vtag",
    )
    text = code + "".join(
        p.read_text(encoding="utf-8") for p in (PLUGIN / "code_manifest" / "templates").iterdir()
    )
    for word in old:
        assert word not in text.lower(), word


def test_lone_surrogate_is_a_clean_error(tmp_path):
    """A lone surrogate in the JSON gives ReportError and a message, not a traceback."""
    r = minimal()
    r["project"] = "a\ud800b"
    r["page"] = {"title": "a\ud800b"}
    with pytest.raises(ReportError):
        render(r)
    src, out = tmp_path / "r.json", tmp_path / "o.html"
    src.write_text(json.dumps(r), encoding="ascii")
    assert main([str(src), str(out)]) == 1 and not out.exists()


def test_bad_input_files_are_clean_errors(tmp_path):
    """Non-UTF-8 and non-JSON input files exit 1; a good file exits 0."""
    src, out = tmp_path / "r.json", tmp_path / "o.html"
    src.write_bytes(b'{"project": "\xff\xfe"}')
    assert main([str(src), str(out)]) == 1
    src.write_text("not json", encoding="utf-8")
    assert main([str(src), str(out)]) == 1
    src.write_text(json.dumps(minimal()), encoding="utf-8")
    assert main([str(src), str(out)]) == 0 and out.exists()


def git(repo: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """Run git in repo and capture its output as text."""
    return subprocess.run(
        ["git", *args], check=False, cwd=repo, capture_output=True, encoding="utf-8", env=env
    )


def root_author_names(repo: Path) -> tuple[list[str], str]:
    """Author names of the root commit(s) of the checkout at repo, or ([], why the checkout cannot say)."""
    try:
        top = git(repo, "rev-parse", "--show-toplevel")
        if top.returncode != 0 or Path(top.stdout.strip()).resolve() != repo.resolve():
            return [], "not a git checkout"
        log = git(repo, "log", "--max-parents=0", "--format=%an")
    except OSError:
        return [], "git is not available"
    names = [line.strip() for line in log.stdout.splitlines() if line.strip()]
    if log.returncode != 0 or not names:
        return [], "git checkout has no commits"
    return names, ""


def name_words(names: list[str]) -> list[str]:
    """The words of 3 or more letters in the names, each also reversed, so a backwards spelling is caught too."""
    words = {word for name in names for word in re.findall(r"[^\W\d_]{3,}", name)}
    return sorted(words | {word[::-1] for word in words})


def name_leaks(repo: Path, words: list[str]) -> list[tuple[str, str]]:
    """(file, word) for each tracked or untracked-but-not-ignored file in repo that holds a word, any case."""
    if not words:
        return []
    pattern = re.compile(r"\b(?:" + "|".join(re.escape(word) for word in words) + r")\b", re.IGNORECASE)
    listing = git(repo, "ls-files", "-z", "-co", "--exclude-standard")
    hits = []
    for rel in listing.stdout.split("\0"):
        path = repo / rel
        if not rel or not path.is_file():
            continue
        match = pattern.search(path.read_bytes().decode("utf-8", "replace"))
        if match:
            hits.append((rel, match.group(0)))
    return hits


def test_owner_name_is_not_in_the_repo():
    """No tracked or untracked-but-not-ignored file holds a word of the root commit's author name."""
    names, why = root_author_names(ROOT)
    if not names:
        pytest.skip(f"cannot read the author name: {why}")
    words = name_words(names)
    if not words:
        pytest.skip("the author name has no word of 3 or more letters")
    hits = name_leaks(ROOT, words)
    assert not hits, "author name found in: " + ", ".join(f"{rel} ({word})" for rel, word in hits)


def test_guard_catches_a_name_word_in_a_committed_or_untracked_file(tmp_path):
    """A temp repo whose root commit carries the name, and that holds a name word in two files, fails the check."""
    names, why = root_author_names(ROOT)
    if not names:
        pytest.skip(f"cannot build the temp repo from the author name: {why}")
    words = name_words(names)
    if len(words) < 2:
        pytest.skip("the author name has fewer than two words of 3 or more letters")
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": names[0],
        "GIT_COMMITTER_NAME": names[0],
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
    }
    git(repo, "init", "-q")
    (repo / "notes.txt").write_text(f"written by {words[0]}\n", encoding="utf-8")
    (repo / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    git(repo, "add", "notes.txt", ".gitignore", env=env)
    assert git(repo, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "root", env=env).returncode == 0
    assert root_author_names(repo) == ([names[0]], "")
    (repo / "untracked.txt").write_text(f"{words[-1][::-1]}\n", encoding="utf-8")
    (repo / "ignored.txt").write_text(f"{words[0]}\n", encoding="utf-8")
    assert {rel for rel, _ in name_leaks(repo, name_words(names))} == {"notes.txt", "untracked.txt"}


def one_rule(**fields) -> dict:
    """The minimal report with its one function changed by fields."""
    r = minimal()
    r["rules"][0].update(fields)
    return r


def test_citation_is_a_link_only_when_it_has_a_safe_one():
    """A citation links to its file line when the repo template and commit allow it; otherwise it is plain text."""
    outcome = [{"operation": "write", "target": "x", "citation": CITE}]
    linked = one_rule(outcomes=outcome)
    linked["repo"] = {"url_template": "https://h.example/{commit}/{file}#{lines}"}
    soup = soup_of(render(linked))
    url = "https://h.example/abc1234/m.py#L3-L4"
    assert [a["href"] for a in soup.select("section.entry a.cite")] == [url]
    assert [a["href"] for a in soup.select("a.cite")] == [url, url]  # the top panel repeats it
    plain = one_rule(outcomes=outcome)
    soup = soup_of(render(plain))
    assert not soup.select("a.cite")
    assert [s.get_text() for s in soup.select("section.entry span.cite")] == ["m.py:3-4 · f"]
    assert [s.get_text() for s in soup.select(".gold span.cite")] == ["m.py:3-4"]  # no function name again
    assert all(a.get("href") for a in soup_of(render(hostile())).select("a.cite"))


def test_mode_tag_shows_only_when_it_says_something():
    """A decision with mode none or no mode gets no mode words; closed, open, was and now do, in plain words."""
    decisions = [
        {"mode": "none", "condition": "a", "citation": CITE},
        {"condition": "b", "citation": CITE},
        {"mode": "closed", "condition": "c", "citation": CITE},
        {"mode": "open", "condition": "d", "citation": CITE},
        {"mode": "was", "condition": "e", "citation": CITE},
        {"mode": "now", "condition": "g", "citation": CITE},
    ]
    soup = soup_of(render(one_rule(decisions=decisions)))
    said = [
        (li.code.get_text(), [t.get_text() for t in li.select(".stop")]) for li in soup.select(".rows li")
    ]
    assert said == [
        ("a", []),
        ("b", []),
        ("c", ["stops with an error"]),
        ("d", ["carries on when the check fails"]),
        ("e", ["as it was before"]),
        ("g", ["as it is now"]),
    ]
    assert "none" not in soup.get_text()


def test_return_only_outcomes_are_a_result_and_side_effects_are_changes():
    """Every outcome is named by its own operation, so a returned value and a side effect stay apart."""

    def said(outcomes):
        soup = soup_of(render(one_rule(outcomes=outcomes)))
        return [li.select_one(".rb").get_text() for li in soup.select("section.entry .rows li")]

    ret = [{"operation": "return", "target": "x", "citation": CITE}]
    assert said(ret) == ["return x"]
    assert said(ret + [{"operation": "write", "target": "log", "citation": CITE}]) == [
        "return x",
        "write log",
    ]


def test_before_outcomes_and_current_outcomes_use_different_labels():
    """What only the old side lists is Gone or Was, and what both list is marked Same."""
    ret = [{"operation": "return", "target": "x", "citation": CITE}]
    write = [{"operation": "write", "target": "log", "citation": CITE}]

    def chips(old, new):
        before = {"explanation": {"text": "was"}, "outcomes": old}
        soup = soup_of(render(one_rule(before=before, outcomes=new)))
        return [
            (li.select_one(".rk").get_text(), li.select_one(".rb").get_text())
            for li in soup.select("section.entry .rows li")
        ]

    assert chips(ret, ret) == [("Same", "return x")]
    assert chips(write, ret) == [("Gone", "write log"), ("New", "return x")]
    other = [{"operation": "write", "target": "audit", "citation": CITE}]
    assert chips(write, other) == [("Changed", "Was: write logNow: write audit")]


def test_file_header_counts_functions_regions_and_mixed_kinds():
    """A Python file header counts functions; another text file counts regions; a mixed group counts both."""
    import copy

    def headed(area, entry, n):
        rule = copy.deepcopy(minimal()["rules"][0])
        rule.update(id=f"r{n}", area=area, entry_point=entry)
        return rule

    report = minimal()
    report["rules"] = [
        headed("m.py", "f (m.py)", 0),
        headed("app.go", "guard (app.go)", 1),
        headed("mixed", "f (lib.py)", 2),
        headed("mixed", "region (lib.go)", 3),
        headed("one.go", "only (one.go)", 4),
    ]
    soup = soup_of(render(report))
    counts = {li.h2.get_text(): li.select_one(".ameta").get_text() for li in soup.select(".toc li.fh")}
    assert counts["m.py"] == "1 function"
    assert counts["app.go"] == "1 region"
    assert counts["one.go"] == "1 region"
    assert counts["mixed"] == "1 function, 1 region"


def test_test_files_come_last_and_start_collapsed_but_stay_listed():
    """Source files come first and test files last, in the panel and in reading order, and every function is listed."""
    import copy

    areas = ["tests/test_a.py", "m.py", "pkg/tests/test_b.py", "app.py"]
    rules = []
    for n, area in enumerate(areas):
        rule = copy.deepcopy(minimal()["rules"][0])
        rule.update(id=f"r{n}", area=area, entry_point=f"f{n} ({area})")
        rules.append(rule)
    report = minimal()
    report["rules"] = rules
    soup = soup_of(render(report))
    assert [h.get_text() for h in soup.select(".toc h2")] == [
        "m.py",
        "app.py",
        "tests/test_a.py",
        "pkg/tests/test_b.py",
    ]
    assert [s["id"] for s in soup.select("section.entry")] == ["r1", "r3", "r0", "r2"]
    assert not soup.select(".toc details")
    assert all(soup.select_one(f'.toc a[href="#r{n}"]') for n in range(len(areas)))


def test_only_a_tests_folder_makes_an_area_a_test_area():
    """Source files named like tests stay source; a file under tests/ or test/ is a test area."""
    from code_manifest.render import is_test_area

    for source in ("src/test_runner.py", "lib/latest_test.py", "testing_utils.py", "contest.py", "m.py"):
        assert not is_test_area(source), source
    for test in ("tests/test_floor.py", "test/helpers.py", "pkg/tests/x.py"):
        assert is_test_area(test), test


def test_a_commit_that_is_not_a_hash_is_plain_text_not_a_link():
    """Only a hex commit builds a link from the template; anything else stays plain text."""
    for commit in ("main", "../etc", "abc", "9c41e2a; x", "G" * 9):
        r = one_rule(outcomes=[{"operation": "write", "target": "x", "citation": {**CITE, "commit": commit}}])
        r["repo"] = {"url_template": "https://h.example/{commit}/{file}#{lines}"}
        soup = soup_of(render(r))
        assert not soup.select("a.cite") and soup.select("span.cite"), commit


def test_sample_page_with_one_skipped_file():
    """A skip adds only the escaped list, in the open, ahead of the folded sections."""
    report = load()
    report["run"]["skipped"] = [{"file": "vendor/a&b.js", "reason": "matches vendor/**"}]
    jsonschema.validate(report, SCHEMA)
    golden = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    after = '<details class="tsec">'
    skipped = (
        '<div class="tsec gap"><h2 class="th">Not explained (1 file)</h2>\n'
        "<ul>\n<li><code>vendor/a&amp;b.js</code> (matches vendor/**)</li>\n</ul>\n</div>\n"
    )
    assert golden.count(after) == 1
    html = render(report)
    assert masked(html) == masked(golden.replace(after, skipped + after))
    assert not soup_of(html).select_one(".gap").find_parent("details")


def test_a_changed_rule_labels_the_current_conditions_now():
    """A Changed rule with a before block puts Now: after Did before: and ahead of the current conditions."""
    html = render(
        one_rule(
            before={
                "explanation": {"text": "was"},
                "decisions": [{"mode": "none", "condition": "old_check", "citation": CITE}],
                "outcomes": [{"operation": "write", "target": "log", "citation": CITE}],
            },
            decisions=[{"mode": "none", "condition": "new_check", "citation": CITE}],
            outcomes=[{"operation": "write", "target": "log", "citation": CITE}],
        )
    )
    rows = soup_of(html).select("section.entry .rows li")
    assert [(li.select_one(".rk").get_text(), li.code.get_text()) for li in rows[:2]] == [
        ("Gone", "old_check"),
        ("New", "new_check"),
    ]


def test_a_rule_without_a_before_block_has_no_now_label():
    """A rule with no before block renders with no Now: label."""
    html = render(
        one_rule(
            decisions=[{"mode": "none", "condition": "new_check", "citation": CITE}],
            outcomes=[{"operation": "write", "target": "log", "citation": CITE}],
        )
    )
    assert "Now:" not in soup_of(html).get_text()


@pytest.mark.parametrize(
    ("target", "shown"),
    [
        ("All Git output", "all Git output"),
        ("An inspection error", "an inspection error"),
        ("Git output", "Git output"),
        ("NUL byte", "NUL byte"),
    ],
)
def test_outcome_targets_lowercase_only_common_opening_words(target, shown):
    """Common opening words lose their capital; names such as Git and NUL keep theirs."""
    before = render(
        one_rule(
            before={
                "explanation": {"text": "was"},
                "outcomes": [{"operation": "read", "target": target, "citation": CITE}],
            },
            outcomes=[{"operation": "read", "target": target, "citation": CITE}],
        )
    )
    text = soup_of(before).get_text()
    assert f"read {shown}" in text
    if shown != target:
        assert f"read {target}" not in text
