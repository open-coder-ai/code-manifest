"""The one link test: symbolic links and junctions are links, a cloud folder and a plain folder are not."""

import os
import stat
from types import SimpleNamespace

import pytest

from code_manifest.links import is_link


@pytest.mark.parametrize(
    ("mode", "tag", "linked"),
    [
        (stat.S_IFDIR, 0x9000301A, False),  # a OneDrive cloud folder
        (stat.S_IFDIR, 0xA0000003, True),  # a junction
        (stat.S_IFDIR, 0xA000000C, True),  # a Windows symbolic link
        (stat.S_IFLNK, 0, True),
        (stat.S_IFDIR, 0, False),
    ],
)
def test_what_counts_as_a_link(mode, tag, linked, monkeypatch):
    monkeypatch.setattr(os, "lstat", lambda path: SimpleNamespace(st_mode=mode, st_reparse_tag=tag))
    assert is_link("folder") is linked


def test_a_plain_folder_and_a_missing_one_are_not_links(tmp_path):
    assert not is_link(tmp_path) and not is_link(tmp_path / "nothing")
