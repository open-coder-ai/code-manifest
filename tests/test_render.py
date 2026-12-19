"""Tests for the renderer: the sample page, escaping, links, and the schema."""

import ast
import json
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
    assert __version__ == "0.1.0"


def test_fixture_matches_schema_and_the_sample_page():
    """The fixture is valid and the sample page in ui/ is exactly what the renderer makes from it."""
    jsonschema.validate(load(), SCHEMA)
    assert render(load()) == (ROOT / "ui" / "index.html").read_text(encoding="utf-8")


def test_sample_page_says_what_the_change_does_without_a_verdict():
    """The page has the summary, before and now, the quoted conditions and a link; no verdict or decision words."""
    html = render(load())
    soup = soup_of(html)
    assert soup.find("span", class_="sline").get_text().startswith("Refunds subtract store credit")
    for needle in ("Before:", "Now.", "order.store_credit_used &gt; 0", "Added", "Removed", "refunds.log"):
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
    assert soup.find("span", class_="aname").get_text() == "m.py"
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
            in "".join(p.read_text(encoding="utf-8") for p in (PLUGIN / "code_manifest").glob("*.py"))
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


def test_owner_name_is_not_in_the_repo():
    """Sample data does not carry the owner's name; the name is spelled backwards here so this file lacks it."""
    first, last = "ihtoJ"[::-1], "narednajaR"[::-1]
    files = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    for rel in files:
        text = (ROOT / rel).read_bytes().decode("utf-8", "replace")
        assert last not in text and first not in text, rel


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
    assert [a["href"] for a in soup.select("a.cite")] == ["https://h.example/abc1234/m.py#L3-L4"]
    plain = one_rule(outcomes=outcome)
    soup = soup_of(render(plain))
    assert not soup.select("a.cite") and [s.get_text() for s in soup.select("span.cite")] == ["m.py:3-4 · f"]
    assert all(a.get("href") for a in soup_of(render(hostile())).select("a.cite"))


def test_mode_tag_shows_only_when_it_says_something():
    """A decision with mode none or no mode gets no mode tag; closed, open, was and now do."""
    decisions = [
        {"mode": "none", "condition": "a", "citation": CITE},
        {"condition": "b", "citation": CITE},
        {"mode": "closed", "condition": "c", "citation": CITE},
    ]
    soup = soup_of(render(one_rule(decisions=decisions)))
    assert [t.get_text() for t in soup.select("li .g-mode")] == ["closed"]
    assert "none" not in soup.get_text()
    assert [li.get_text(" ", strip=True).split(" at ")[0] for li in soup.select(".conds li")] == [
        "when a",
        "when b",
        "closed when c",
    ]


def test_return_only_outcomes_are_a_result_and_side_effects_are_changes():
    """A block whose outcomes all return a value says Result; any other operation says Changes."""
    ret = [{"operation": "return", "target": "x", "citation": CITE}]
    text = soup_of(render(one_rule(outcomes=ret))).get_text()
    assert "Result:" in text and "Changes:" not in text
    mixed = ret + [{"operation": "write", "target": "log", "citation": CITE}]
    text = soup_of(render(one_rule(outcomes=mixed))).get_text()
    assert "Changes:" in text and "Result:" not in text


def test_test_files_come_last_and_start_collapsed_but_stay_listed():
    """Source areas come first and open; test areas come last, collapsed, and every function is still there."""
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
    groups = soup.select("details.area")
    assert [g.select_one(".aname").get_text() for g in groups] == [
        "m.py",
        "app.py",
        "tests/test_a.py",
        "pkg/tests/test_b.py",
    ]
    assert [g.has_attr("open") for g in groups] == [True, True, False, False]
    assert all(soup.select_one("#r" + str(n)) for n in range(len(areas)))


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
