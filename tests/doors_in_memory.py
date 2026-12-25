"""What doors() makes of two versions held here: no repository, so a case costs no git process.

The same calls as test_doors.found and moves, for cases that need nothing of git itself. A file named on one
side only is empty on the other.
"""

import difflib

import pytest

from code_manifest import doors
from code_manifest.changes import Changes


def found(_, before: dict, after: dict) -> list[dict]:
    files = sorted({*before, *after})
    sides = {side: {f: held.get(f, "") for f in files} for side, held in (("base", before), ("head", after))}
    changes = Changes()
    for file in files:
        lines = [sides[side][file].splitlines() for side in ("base", "head")]
        if sides["base"][file] == sides["head"][file]:
            continue
        spans = {"old": [], "new": []}
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, *lines, autojunk=False).get_opcodes():
            if tag != "equal":
                spans["old"] += [(i1 + 1, i2)] * (i2 > i1)
                spans["new"] += [(j1 + 1, j2)] * (j2 > j1)
        changes.python[file] = spans
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(doors, "read_source", lambda repo, commit, file: sides[commit].get(file))
        patch.setattr(doors, "elsewhere", lambda repo, commit, needles: list(sides[commit]))
        return doors.doors("", "base", "head", changes)["found"]


def moves(_, before: dict, after: dict) -> list[list]:
    return sorted([d["door"], d["move"]] for d in found(_, before, after))
