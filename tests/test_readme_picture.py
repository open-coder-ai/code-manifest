"""The README's report picture is drawn by docs/assets/draw_report.py from the demo report; it must not fall
behind it."""

import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "docs" / "assets"
sys.path.insert(0, str(ASSETS))

import draw_report

REPORT = json.loads(draw_report.FIXTURE.read_text(encoding="utf-8"))
PICTURES = draw_report.pictures(REPORT)


def test_the_committed_pictures_equal_a_fresh_drawing():
    for name, svg in PICTURES.items():
        assert (ASSETS / name).read_text(encoding="utf-8") == svg, (
            f"docs/assets/{name} is stale; redraw: python docs/assets/draw_report.py"
        )


def test_a_changed_report_changes_both_pictures():
    changed = copy.deepcopy(REPORT)
    changed["rules"][0]["example"]["text"] = "Another example."
    for name, svg in draw_report.pictures(changed).items():
        assert svg != PICTURES[name] and "Another example." in svg, name


def test_the_pictures_are_real_text_at_their_own_size_and_load_nothing():
    for (name, svg), wide in zip(PICTURES.items(), (838, 358), strict=True):
        assert f'width="{wide}"' in svg.split(">")[0], name
        assert min(int(size) for size in re.findall(r'font-size="(\d+)"', svg)) >= 13, name
        for value in re.findall(r' (?:x|y|width|height|rx|cx|cy|r|font-size)="([^"]*)"', svg):
            assert re.fullmatch(r"-?\d+|url\(#\w+\)", value), (name, value)
        assert not re.search(r"foreignObject|<image|<script|@import|href=|url\((?!#)", svg), name


def test_the_readme_shows_both_and_says_they_are_shortened():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    line = next(line for line in readme.split("\n") if "report.svg" in line)
    assert 'srcset="docs/assets/report-narrow.svg"' in line and "shortened" in line
    assert not (ASSETS / "report.png").exists()
