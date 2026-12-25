"""A package the project takes from a place of its own is told by that place, not by its version."""

import pytest
from doors_in_memory import moves

# id: (file, the lines before the package, the package, a new version of it, the same taken from elsewhere)
FORMS = {
    "a crate by its path": (
        "Cargo.toml",
        "[dependencies]\n",
        'core = { version = "0.4.1", path = "crates/core" }\n',
        'core = { version = "0.4.2", path = "crates/core" }\n',
        'core = { version = "0.4.1", path = "crates/other" }\n',
    ),
    "a crate at a revision": (
        "Cargo.toml",
        "[dependencies]\n",
        'core = { version = "1.0", git = "https://git.example.com/a/core", rev = "abc" }\n',
        'core = { version = "1.1", git = "https://git.example.com/a/core", rev = "abc" }\n',
        'core = { version = "1.0", git = "https://git.example.com/a/core", rev = "def" }\n',
    ),
    "a gem by its path": (
        "Gemfile",
        "source 'https://rubygems.org'\n",
        "gem 'core', '1.2', path: 'engines/core'\n",
        "gem 'core', '1.3', path: 'engines/core'\n",
        "gem 'core', '1.2', path: 'engines/other'\n",
    ),
    "a gem at a tag": (
        "Gemfile",
        "source 'https://rubygems.org'\n",
        "gem 'core', '1.2', git: 'https://git.example.com/a/core', tag: 'v1'\n",
        "gem 'core', '1.3', git: 'https://git.example.com/a/core', tag: 'v1'\n",
        "gem 'core', '1.2', git: 'https://git.example.com/a/core', tag: 'v2'\n",
    ),
    "a Poetry table": (
        "pyproject.toml",
        "[tool.poetry.dependencies]\n",
        'core = { version = "1.0", git = "https://git.example.com/a/core", branch = "main" }\n',
        'core = { version = "1.1", git = "https://git.example.com/a/core", branch = "main" }\n',
        'core = { version = "1.0", git = "https://git.example.com/a/core", branch = "next" }\n',
    ),
}


@pytest.mark.parametrize("name", FORMS)
def test_a_new_version_of_it_says_nothing(tmp_path, name):
    file, head, one, newer, _ = FORMS[name]
    assert moves(tmp_path, {file: head + one}, {file: head + newer}) == []


@pytest.mark.parametrize("name", FORMS)
def test_another_place_is_still_said(tmp_path, name):
    file, head, one, _, elsewhere = FORMS[name]
    assert ["new-package", "new"] in moves(tmp_path, {file: head + one}, {file: head + elsewhere})
