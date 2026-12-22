"""Which git the floor starts: the first on an absolute PATH entry that does not lie in the project."""

import os
import shutil
from pathlib import Path

import pytest

from code_manifest import cli
from code_manifest.gitexe import NAME, GitMissing, git_exe
from code_manifest.ids import Store, git_command

SENTENCE = "git was not found on an absolute PATH entry outside the project."


def planted(folder: Path) -> Path:
    """A file named as git is, that could be started."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / NAME
    path.write_text("#!/bin/sh\nexit 1\n", encoding="ascii")
    path.chmod(0o755)
    return path


@pytest.fixture
def setup(tmp_path, monkeypatch):
    """A project with a git of its own, the person's git outside it, and the project as current folder."""
    project, own = tmp_path / "project", tmp_path / "own"
    (project / ".git").mkdir(parents=True)
    planted(project)
    planted(own)
    monkeypatch.chdir(project)

    def path(*entries) -> None:
        monkeypatch.setenv("PATH", os.pathsep.join([*map(str, entries), str(own)]))

    return project, str(own / NAME), path


def test_an_empty_or_relative_path_entry_is_not_used(setup):
    project, own, path = setup
    planted(project / "bin")
    path("", ".", "bin")
    assert git_exe(str(project)) == own


@pytest.mark.parametrize("repo", ["project", "project/pkg"])
def test_a_path_entry_inside_the_project_is_not_used(setup, repo):
    """The project is the whole work tree, also when a folder inside it is the one named."""
    project, own, path = setup
    (project / "pkg").mkdir()
    planted(project / "tools")
    path(project / "tools")
    assert git_exe(str(project.parent / repo)) == own


def test_a_path_entry_into_the_project_by_a_link_is_not_used(setup, tmp_path):
    project, own, path = setup
    planted(project / "tools")
    (tmp_path / "linked").symlink_to(project / "tools", target_is_directory=True)
    (tmp_path / "holds").mkdir()
    (tmp_path / "holds" / NAME).symlink_to(project / "tools" / NAME)
    path(tmp_path / "linked", tmp_path / "holds")
    assert git_exe(str(project)) == own


def test_a_link_in_the_project_that_leads_out_is_not_used(setup, tmp_path):
    """The project decides where its own links lead."""
    project, own, path = setup
    planted(tmp_path / "other")
    (project / "tools").symlink_to(tmp_path / "other", target_is_directory=True)
    path(project / "tools")
    assert git_exe(str(project)) == own


def test_a_comparison_of_two_folders_leaves_out_the_working_folder(setup):
    project, own, path = setup
    path(project)
    cmd, _ = git_command(Store(str(project / ".code-manifest" / "folders.git")))
    assert cmd[0] == own


def test_no_git_is_said_in_one_sentence(setup, monkeypatch, capsys):
    project, _, _ = setup
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(project)]))
    with pytest.raises(GitMissing, match=SENTENCE):
        git_exe(str(project))
    span = "main..topic"
    for args in (["launch", "--repo", str(project), "--range", span], ["changed", str(project), span]):
        assert cli.main(args) == 1
        assert capsys.readouterr().err == SENTENCE + "\n"
    assert cli.main(["setup", "opencode", "--project"]) == 1
    assert capsys.readouterr().err == "code-manifest setup: " + SENTENCE + "\n"


def test_the_persons_git_is_the_one_found_without_a_project_path(tmp_path):
    """On a plain PATH the answer is the git a bare start found before."""
    assert os.path.samefile(git_exe(str(tmp_path)), shutil.which("git"))
