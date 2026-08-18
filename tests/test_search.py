from __future__ import annotations

import pytest

from icon_mixer.core import search


def test_squash_strips_separators() -> None:
    assert search.squash("system-switch-user") == "systemswitchuser"
    assert search.squash("Edit_Copy") == "editcopy"
    assert search.squash("folder open") == "folderopen"


@pytest.mark.parametrize(
    ("query", "name"),
    [
        # The case that motivated this: Kora's name finds Breeze's.
        ("switchuser", "system-switch-user"),
        ("switch-user", "system-switch-user"),
        ("system switch", "system-switch-user"),
        ("editcopy", "edit-copy"),
        ("edit copy", "edit-copy"),
        ("EDIT-COPY", "edit-copy"),
        ("folder", "folder-documents"),
    ],
)
def test_matching_ignores_separators_and_case(query: str, name: str) -> None:
    assert search.matches(name, search.tokenize(query))


@pytest.mark.parametrize(
    ("query", "name"),
    [
        ("switchuser", "system-shutdown"),
        ("edit copy", "edit-cut"),
        ("firefox", "thunderbird"),
    ],
)
def test_non_matches(query: str, name: str) -> None:
    assert not search.matches(name, search.tokenize(query))


def test_empty_query_matches_everything() -> None:
    assert search.matches("anything", search.tokenize("   "))
    assert search.tokenize("") == []
