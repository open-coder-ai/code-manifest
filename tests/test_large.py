"""Tests for large reports: folding, ordering, splitting by file, save writing the page, usage."""

import json
import subprocess

import jsonschema
import pytest
import test_floor
from bs4 import BeautifulSoup
from test_floor import PLUGIN, SCHEMA, audit_rule, guard_rule, make_draft, run_dir, save
from test_render import minimal

from code_manifest import cli
from code_manifest.render import SPLIT_ABOVE, page_name, render, render_pages

repo = test_floor.repo  # the git fixture of test_floor


def rule(n, file="a.py", behaviour=None, status="changed", text="does a thing"):
    """One rule for function fn<n> of a file."""
    r = {
        "id": f"R-{n}",
        "title": f"fn{n}",
        "status": status,
        "entry_point": f"fn{n} ({file})",
        "explanation": {"text": text},
    }
    if behaviour:
        r["behaviour"] = behaviour
    return r


def report_of(*rules):
    """A report holding the rules."""
    r = minimal()
    r["rules"] = list(rules)
    return r


def soup(page):
    """Parse a page."""
    return BeautifulSoup(page, "html.parser")


def entries(page, inside=None):
    """The entry_point of each entry view, or of each one the panel folds (inside=True) or leaves open."""
    folded = {a["href"][1:] for a in page.select(".toc details.fold a")}
    return [
        s.select_one(".rentry").text
        for s in page.select("section.entry")
        if inside is None or (s["id"] in folded) is inside
    ]


def test_unchanged_functions_fold_into_one_line_per_file():
    """Unchanged functions sit in one fold per file, names listed; changed ones stay outside it."""
    rules = [rule(1, behaviour="changed"), rule(2, behaviour="unchanged"), rule(3, behaviour="unchanged")]
    rules.append(rule(4, file="b.py", behaviour="unchanged"))
    page = soup(render(report_of(*rules)))
    folds = page.select(".toc details.fold")
    assert len(folds) == 2
    assert [f.select_one("summary").get_text(" ", strip=True) for f in folds] == [
        "Behaviour unchanged 2 functions",
        "Behaviour unchanged 1 function",
    ]
    assert [a.select_one(".nt").text for a in folds[0].select("a")] == ["fn2", "fn3"]
    assert not any(f.has_attr("open") for f in folds)
    assert entries(page, inside=False) == ["fn1 (a.py)"]


def test_folding_follows_the_field_not_the_prose():
    """Prose that says nothing changed does not fold; the field does."""
    said = "Same behaviour as before: annotations only."
    page = soup(
        render(
            report_of(
                rule(1, behaviour="changed", text=said),
                rule(2, behaviour="unchanged", text="Checks the name."),
                rule(3, text=said),
            )
        )
    )
    assert entries(page, inside=True) == ["fn2 (a.py)"]


@pytest.mark.parametrize("status", ["new", "missing"])
def test_added_and_removed_functions_never_fold(status):
    """Only a changed function can be folded."""
    page = soup(render(report_of(rule(1, behaviour="unchanged", status=status))))
    assert not page.select("details.fold")
    assert len(page.select("section.entry")) == 1


def test_a_rule_without_the_field_is_shown_in_full():
    """Older reports have no behaviour field and read as before."""
    page = soup(render(report_of(rule(1), rule(2))))
    assert not page.select("details.fold") and len(page.select("section.entry")) == 2
    assert not page.select("section.entry details[open]")


def test_behaviour_changes_come_first_in_each_file():
    """Within a file the entries that changed come before the fold, whatever the input order."""
    rules = [rule(1, behaviour="unchanged"), rule(2, behaviour="changed"), rule(3, behaviour="unchanged")]
    rules += [rule(4, behaviour="changed"), rule(5)]
    page = soup(render(report_of(*rules)))
    assert entries(page)[:3] == ["fn2 (a.py)", "fn4 (a.py)", "fn5 (a.py)"]
    assert entries(page, inside=True) == ["fn1 (a.py)", "fn3 (a.py)"]
    links = page.select(".toc li[class^=n] a, .toc li[class^=q]")
    assert [bool(item.find("details")) for item in links] == [False] * 4 + [True, False, False]


def big(n, files=3):
    """A report of n rules over some files, every fifth one changing behaviour."""
    rules = [
        rule(i, file=f"pkg/f{i % files}.py", behaviour="changed" if i % 5 == 0 else "unchanged")
        for i in range(n)
    ]
    return report_of(*rules)


def test_at_the_limit_the_page_stays_whole_and_above_it_splits():
    """150 functions are one page; 151 are an index plus a page per file."""
    assert list(render_pages(big(SPLIT_ABOVE))) == ["code-manifest-report.html"]
    pages = render_pages(big(SPLIT_ABOVE + 1))
    assert list(pages) == [
        "code-manifest-report.html",
        "code-manifest-report-pkg-f0-py.html",
        "code-manifest-report-pkg-f1-py.html",
        "code-manifest-report-pkg-f2-py.html",
    ]


def test_split_index_lists_behaviour_changes_and_links_every_file():
    """The index shows the behaviour changes and a table of files; every link lands on a page and anchor."""
    report = big(SPLIT_ABOVE + 1)
    pages = render_pages(report)
    index = soup(pages["code-manifest-report.html"])
    assert not index.select("section.entry")
    changed = [r for r in report["rules"] if r.get("behaviour") == "changed"]
    heading = [h.text for h in index.select("h2.th")]
    assert f"Functions with a behaviour change ({len(changed)})" in heading and "Files (3)" in heading
    links = [a["href"] for a in index.select("article a") if not a["href"].startswith(("http", "#"))]
    # Each changed entry is linked by the table and each of 3 files once; "Look at this first" links three,
    # seven more in its fold, and one link for the rest.
    assert len(links) == len(changed) + 3 + 3 + 7 + 1
    for href in links:
        name, _, anchor = href.partition("#")
        assert name in pages
        assert not anchor or soup(pages[name]).find(id=anchor)
    rows = {r.find("td").text: [td.text for td in r.find_all("td")[1:]] for r in index.select("tbody tr")}
    assert rows["pkg/f0.py"] == ["51", "11", "40"]


def test_split_file_page_holds_only_its_file_and_links_back():
    """A file page has that file's functions, its fold, and a link to the index."""
    report = big(SPLIT_ABOVE + 1)
    page = soup(render_pages(report)["code-manifest-report-pkg-f1-py.html"])
    titles = entries(page)
    assert titles and all("pkg/f1.py" in t for t in titles)
    assert len(titles) == sum(1 for r in report["rules"] if "pkg/f1.py" in r["entry_point"])
    assert page.select("details.fold") and page.select_one("header a")["href"] == "code-manifest-report.html"
    assert page.select_one(".toc .back a")["href"] == "code-manifest-report.html"


def test_page_names_stay_unique():
    """Two files that slug alike get two pages."""
    names = page_name(["a/b.py", "a-b.py", "a_b.py"])
    assert len(set(names.values())) == 3 and all(n.endswith(".html") for n in names.values())


def test_page_is_static_html():
    """No script or form on a split page."""
    for page in render_pages(big(SPLIT_ABOVE + 1)).values():
        assert "<script" not in page and "<form" not in page


def test_schema_accepts_behaviour_and_usage_and_nothing_else():
    """The behaviour field takes two values; usage takes four numbers."""
    report = report_of(rule(1, behaviour="unchanged"))
    report["run"] = {
        "id": "x",
        "usage": {"total_tokens": 5, "tool_uses": 1, "duration_ms": 9, "cost_usd": 0.5},
    }
    jsonschema.validate(report, SCHEMA)
    report["rules"][0]["behaviour"] = "same"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(report, SCHEMA)
    report["rules"][0]["behaviour"] = "changed"
    report["run"]["usage"]["model"] = "x"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(report, SCHEMA)


def test_save_writes_the_page_itself(repo, capsys):
    """After save alone, the page exists, matches the render, and show still gives the same page."""
    path, base, head = repo
    guard = guard_rule(base, head)
    guard["behaviour"] = "changed"
    assert save(path, make_draft(guard, audit_rule(head)), base, head) == 0
    page = (run_dir(path) / "code-manifest-report.html").read_text(encoding="utf-8")
    report = json.loads((run_dir(path) / "report.json").read_text(encoding="utf-8"))
    assert page == render(report) and "guard" in page
    (run_dir(path) / "code-manifest-report.html").unlink()
    assert cli.main(["show", str(run_dir(path))]) == 0
    assert (run_dir(path) / "code-manifest-report.html").read_text(encoding="utf-8") == page
    assert "Explainer use: unmeasured" in page


def test_a_refused_draft_writes_no_page(repo):
    """A draft that fails a check leaves no page."""
    path, base, head = repo
    bad = guard_rule(base, head)
    bad["explanation"]["text"] = "This is a bug."
    assert save(path, make_draft(bad), base, head) == 1
    assert not (run_dir(path) / "code-manifest-report.html").exists()


def test_save_writes_every_page_of_a_large_report(tmp_path):
    """Save of a draft above the limit writes the index and a page per file."""
    n = SPLIT_ABOVE + 1
    cmd = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*cmd, "init", "-q"], check=True)
    for ret, msg in (("x", "base"), ("x + 1", "head")):
        for k in range(2):
            fns = [f"def f{i}(x):\n    return {ret}\n" for i in range(k, n, 2)]
            # One blank line between functions, as the citations assume.
            (tmp_path / f"m{k}.py").write_text("\n".join(fns))
        subprocess.run([*cmd, "add", "-A"], check=True)
        subprocess.run([*cmd, "commit", "-q", "-m", msg], check=True)
    base, head = (
        subprocess.run([*cmd, "rev-parse", r], check=True, capture_output=True, text=True).stdout.strip()
        for r in ("HEAD~1", "HEAD")
    )
    rules = []
    for i in range(n):
        line = (i // 2) * 3 + 2  # each function is two lines plus one blank between
        c = {
            "file": f"m{i % 2}.py",
            "function": f"f{i}",
            "start_line": line,
            "end_line": line,
            "commit": head,
        }
        rules.append(
            {
                "title": f"f{i}",
                "status": "changed",
                "behaviour": "changed",
                "entry_point": f"f{i} (m{i % 2}.py)",
                "explanation": {"text": "Returns x plus one."},
                "outcomes": [{"operation": "return", "target": "x + 1", "citation": c}],
            }
        )
    assert save(tmp_path, make_draft(*rules), base, head) == 0
    names = sorted(p.name for p in run_dir(tmp_path).glob("*.html"))
    stems = ["report-m0-py", "report-m1-py", "report"]
    assert names == [f"code-manifest-{stem}.html" for stem in stems]


def test_usage_command_records_what_was_measured_and_shows_it(repo):
    """usage writes the numbers into report.json and the footer; unset numbers stay out."""
    path, base, head = repo
    assert save(path, make_draft(guard_rule(base, head)), base, head) == 0
    out = str(run_dir(path))
    assert (
        cli.main(["usage", out, "--total-tokens", "123456", "--tool-uses", "7", "--duration-ms", "480000"])
        == 0
    )
    report = json.loads((run_dir(path) / "report.json").read_text(encoding="utf-8"))
    assert report["run"]["usage"] == {"total_tokens": 123456, "tool_uses": 7, "duration_ms": 480000}
    page = (run_dir(path) / "code-manifest-report.html").read_text(encoding="utf-8")
    assert "Explainer use: 123,456 tokens, 7 tool calls, 480 s" in page
    jsonschema.validate(report, SCHEMA)


def test_usage_without_a_report_is_a_clean_error(tmp_path, capsys):
    """No report.json: exit 1, no traceback."""
    assert cli.main(["usage", str(tmp_path), "--total-tokens", "1"]) == 1


def test_explainer_and_skill_carry_the_new_steps():
    """The explainer sets behaviour; the skill needs no show step and records usage only when reported."""
    agent = (PLUGIN / "agents" / "explainer.md").read_text(encoding="utf-8")
    skill = (PLUGIN / "skills" / "code-manifest" / "SKILL.md").read_text(encoding="utf-8")
    assert "`behaviour`" in agent and "`unchanged`" in agent
    assert "no separate render step" in skill and "code-manifest usage" in skill
    assert "Run `code-manifest show" not in skill


def test_a_very_long_file_name_gives_a_short_page_name():
    """A 300-character area name still makes a file name the file system accepts, and two of them stay apart."""
    long = "d" * 300
    names = page_name([long + "/a.py", long + "/b.py"])
    assert all(len(n) < 100 for n in names.values()) and len(set(names.values())) == 2


def test_show_removes_file_pages_left_by_an_earlier_larger_run(tmp_path):
    """After a smaller report is shown, the file pages of the larger one are gone; other files stay.

    A report.html or report-*.html lying there may be another tool's: show neither deletes nor writes it.
    """
    out = tmp_path
    (out / "report.json").write_text(json.dumps(big(SPLIT_ABOVE + 1)))
    kept = ("notes.html", "report.html", "report-pkg-f0-py.html")
    for name in kept:
        (out / name).write_text("keep")
    assert cli.main(["show", str(out)]) == 0
    assert (out / "code-manifest-report-pkg-f0-py.html").exists()
    (out / "report.json").write_text(json.dumps(big(3)))
    assert cli.main(["show", str(out)]) == 0
    assert sorted(p.name for p in out.glob("*.html")) == sorted(["code-manifest-report.html", *kept])
    assert all((out / name).read_text() == "keep" for name in kept)


def test_split_report_lists_skips_once_on_the_index():
    report = report_of(*(rule(i) for i in range(SPLIT_ABOVE + 1)))
    report["run"] = {"id": "sample", "skipped": [{"file": "deps.lock", "reason": "matches *.lock"}]}
    pages = render_pages(report)
    assert "deps.lock" in pages.pop("code-manifest-report.html")
    assert pages and all("Not explained" not in page for page in pages.values())


def test_the_split_index_names_each_function_by_its_title_with_the_code_name_under_it():
    """The index table leads with the rule's title and puts the code name small under it, as closed rows do."""
    rules = [
        {
            "id": f"R{i}",
            "title": "Store <the> order",
            "entry_point": f"save_{i} (a.py)",
            "status": "changed",
            "area": "a.py",
        }
        for i in range(SPLIT_ABOVE + 1)
    ]
    rules[1]["title"] = "save_1"
    pages = render_pages({"project": "p", "summary": "s", "rules": rules, "sections": []})
    soup = BeautifulSoup(pages["code-manifest-report.html"], "html.parser")
    cells = [row.td for row in soup.select("tbody tr") if row.td.a["href"].endswith(("#R0", "#R1"))]
    assert [(c.a.get_text(), [s.get_text() for s in c.select("span.ccode")]) for c in cells[:2]] == [
        ("Store <the> order", ["save_0"]),
        ("save_1", []),
    ]
