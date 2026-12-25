"""A deleted file that was empty is named, and two empty files with nothing in common are no rename."""

from test_regions import commit_pair, git

from code_manifest.changes import inspect_range


def pair(tmp_path, before: dict, after: dict, gone: list):
    """The changes between two commits, the second of which also deletes some files."""
    base, _ = commit_pair(tmp_path, before, after)
    for name in gone:
        (tmp_path / name).unlink()
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "gone")
    return inspect_range(str(tmp_path), base, "HEAD")


def rows(changes) -> list:
    return sorted((r["file"], r["reason"]) for r in changes.skipped)


def test_a_deleted_empty_file_is_named(tmp_path):
    changes = pair(tmp_path, {"a/.gitkeep": "", "x.py": "a = 1\n"}, {"x.py": "a = 2\n"}, ["a/.gitkeep"])
    assert rows(changes) == [("a/.gitkeep", "deleted; it was empty")]


def test_two_unrelated_empty_files_are_no_rename(tmp_path):
    changes = pair(tmp_path, {"a/index.ts": ""}, {"b/.gitkeep": ""}, ["a/index.ts"])
    assert changes.renamed == {}
    assert rows(changes) == [("a/index.ts", "deleted; it was empty")]


def test_an_empty_file_that_keeps_its_name_is_still_a_rename(tmp_path):
    changes = pair(tmp_path, {"a/__init__.py": ""}, {"b/__init__.py": ""}, ["a/__init__.py"])
    assert changes.renamed == {"b/__init__.py": "a/__init__.py"}
    assert rows(changes) == []


def test_a_deleted_file_with_lines_is_no_empty_file(tmp_path):
    changes = pair(tmp_path, {"a.sh": "make\n"}, {"b.txt": "1\n"}, ["a.sh"])
    assert rows(changes) == []
