"""The README keeps its note on reading a stranger's code, with its three points."""

from pathlib import Path

import pytest

README = Path(__file__).resolve().parent.parent / "README.md"


def note():
    """The quoted block that opens with the question, as one lower-case text for each of its lines."""
    lines = README.read_text(encoding="utf-8").splitlines()
    start = next(
        (n for n, line in enumerate(lines) if line.startswith("> **Is it a stranger's code?**")), None
    )
    assert start is not None, "the note is missing"
    found = []
    for line in lines[start:]:
        if not line.startswith(">"):
            break
        found.append(line.lstrip("> ").lower())
    return found


def test_the_note_stands_after_the_install_part():
    text = README.read_text(encoding="utf-8")
    assert text.index("## Install") < text.index("> **Is it a stranger's code?**") < text.index("## Try it")
    assert "safe" in note()[0] and "not to run it" in note()[0]


@pytest.mark.parametrize(
    "words",
    [("know", "comes from"), ("throwaway", "keys"), ("keep", "up to date")],
    ids=["know the code", "a place apart", "up to date"],
)
def test_the_note_holds_each_of_its_points(words):
    points = [line for line in note() if line.startswith("- ")]
    assert any(all(word in point for word in words) for point in points), words
