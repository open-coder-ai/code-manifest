"""An entry point "name (file)" is read one way everywhere, whatever brackets either half holds."""

import pytest
from bs4 import BeautifulSoup
from test_render import CITE, minimal

from code_manifest import cite, impact, render

PLAIN = [
    ("QuoteScreen", "src/app/(tabs)/index.tsx"),
    ("Page", "app/(auth)/(login)/page.tsx"),
    ("Screen", "app/users/[id].tsx"),
    ("open", "my app/shop list/index.ts"),
    ("load", "src/old (v1)/a.ts"),
    ('it("adds (two)")', "lib/sum.test.js"),
    ("func (s *Server) Run", "cmd/server.go"),
    ('it("smile :)")', "lib/face.test.js"),
    ("Screen", "src\\app\\(tabs)\\index.tsx"),
    ("open", "docs/a) notes.md"),
]


def rule_of(name, file, **more):
    return {**minimal()["rules"][0], "entry_point": f"{name} ({file})", **more}


def cited(rule, file):
    """The rule with one outcome that cites the file."""
    outcome = {"operation": "returns", "target": "x", "citation": {**CITE, "file": file}}
    return {**rule, "outcomes": [outcome]}


@pytest.mark.parametrize(("name", "file"), PLAIN)
def test_name_and_file_are_read_whole(name, file):
    rule = rule_of(name, file)
    assert (render.code_name(rule), render.rule_file(rule), render.area_of(rule)) == (name, file, file)
    assert impact.entry_identity(rule) == (file.replace("\\", "/"), name)


@pytest.mark.parametrize(("name", "file"), PLAIN[:4])
def test_the_page_names_the_file_in_the_list_and_the_heading(name, file):
    report = {**minimal(), "rules": [cited(rule_of(name, file), file)]}
    page = BeautifulSoup(render.render(report), "html.parser")
    label = page.select_one(".fh h2")
    assert label.get_text() == file  # the folders are there for a screen reader and a copy
    shown = file if " " in file else file.rsplit("/", 1)[-1]
    assert label.find(string=True, recursive=False) == shown
    entry = page.select("section.view")[1]
    assert f"{name} in {file}" in " ".join(entry.get_text().split())


# A folder whose " (" is never closed reads like the end of the name.
UNMATCHED = "app/a (b/x.py"


def test_an_unmatched_bracket_in_a_folder_is_told_apart_by_a_citation():
    rule = cited(rule_of("f", UNMATCHED), UNMATCHED)
    assert (render.code_name(rule), render.rule_file(rule)) == ("f", UNMATCHED)
    assert impact.entry_identity(rule) == (UNMATCHED, "f")


def test_an_unmatched_bracket_with_no_citation_of_the_file_is_cut_at_the_last_one():
    """Nothing tells the two apart: the text from the last " (" that closes is shown as the file."""
    rule = rule_of("f", "a (b/x.py")
    assert (render.code_name(rule), render.rule_file(rule)) == ("f (a", "b/x.py")


def test_a_citation_of_another_file_does_not_move_the_cut():
    rule = cited(rule_of("run (all)", "src/a.py"), "a.py")
    assert (render.code_name(rule), render.rule_file(rule)) == ("run (all)", "src/a.py")


def test_a_cited_windows_path_matches_an_entry_written_with_slashes():
    rule = cited(rule_of("f", UNMATCHED), UNMATCHED.replace("/", "\\"))
    assert render.rule_file(rule) == UNMATCHED


@pytest.mark.parametrize("entry", ["handle()", "main", "Changes (v2) of it", "call ()"])
def test_an_entry_that_names_no_file_has_none(entry):
    rule = {**minimal()["rules"][0], "entry_point": entry}
    assert impact.entry_identity(rule) is None
    assert render.code_name(rule) == entry


def test_a_lane_is_matched_to_a_region_with_brackets_in_its_folder():
    rule = cited(rule_of("Sender", UNMATCHED), UNMATCHED)
    assert cite._describes(rule, "Sender")
