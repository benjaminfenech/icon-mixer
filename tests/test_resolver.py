from __future__ import annotations

from pathlib import Path

import pytest

from icon_mixer.core import index_parser, resolver
from icon_mixer.core.library import Library
from icon_mixer.core.project import MixProject, Selection
from icon_mixer.core.resolver import Origin


@pytest.fixture
def library(breeze_like: Path, kora_like: Path) -> Library:
    lib = Library()
    lib.add(index_parser.load_theme(breeze_like), use_cache=False)
    lib.add(index_parser.load_theme(kora_like), use_cache=False)
    return lib


@pytest.fixture
def project(library: Library) -> MixProject:
    return MixProject(base_theme_name="breezish", sources=library.theme_ids())


def test_unruled_unpicked_icons_come_from_the_base(library, project) -> None:
    result = resolver.resolve(project, library, "firefox")
    assert result.origin is Origin.BASE
    assert result.selection is None
    assert result.from_base


def test_a_category_rule_supplies_the_whole_category(library, project) -> None:
    kora = library.by_internal_name("korish")
    project.set_context_rule("Places", kora.theme_id)

    # folder is a Places icon in korish, so the rule takes over.
    result = resolver.resolve(project, library, "folder")
    assert result.origin is Origin.RULE
    assert result.rule_context == "Places"
    assert result.selection.source == kora.theme_id
    assert result.selection.context == "Places"

    # firefox is an Applications icon, so it is untouched.
    assert resolver.resolve(project, library, "firefox").origin is Origin.BASE


def test_a_rule_does_not_bite_when_the_theme_lacks_the_icon(library, project) -> None:
    kora = library.by_internal_name("korish")
    project.set_context_rule("Actions", kora.theme_id)

    # korish has no Actions icons at all, so edit-copy still comes from the base.
    assert resolver.resolve(project, library, "edit-copy").origin is Origin.BASE


def test_an_explicit_pick_beats_a_rule(library, project) -> None:
    kora = library.by_internal_name("korish")
    breeze = library.by_internal_name("breezish")
    project.set_context_rule("Places", kora.theme_id)

    assert resolver.resolve(project, library, "folder").origin is Origin.RULE

    project.select("folder", Selection.from_theme(breeze.theme_id))
    result = resolver.resolve(project, library, "folder")
    assert result.origin is Origin.SELECTION
    assert result.selection.source == breeze.theme_id


def test_clearing_a_pick_falls_back_to_the_rule_not_the_base(library, project) -> None:
    kora = library.by_internal_name("korish")
    breeze = library.by_internal_name("breezish")
    project.set_context_rule("Places", kora.theme_id)
    project.select("folder", Selection.from_theme(breeze.theme_id))

    project.clear_selection("folder")
    result = resolver.resolve(project, library, "folder")
    assert result.origin is Origin.RULE
    assert result.selection.source == kora.theme_id


def test_rule_covered_names_excludes_explicit_picks(library, project) -> None:
    kora = library.by_internal_name("korish")
    project.set_context_rule("Applications", kora.theme_id)

    covered = resolver.rule_covered_names(project, library)
    assert covered == {"firefox", "thunderbird"}

    project.select("firefox", Selection.from_theme(library.theme_ids()[0]))
    assert resolver.rule_covered_names(project, library) == {"thunderbird"}


def test_rule_pointing_at_a_missing_theme_is_ignored(library, project) -> None:
    project.set_context_rule("Places", "/gone/for/good")
    assert resolver.resolve(project, library, "folder").origin is Origin.BASE
    assert resolver.rule_covered_names(project, library) == set()


def test_rule_size_and_affected_count(library, project) -> None:
    kora = library.by_internal_name("korish")
    project.set_context_rule("Applications", kora.theme_id)

    assert resolver.rule_size(library, "Applications", kora.theme_id) == 2
    assert resolver.rule_size(library, "Actions", kora.theme_id) == 0
    assert resolver.affected_count(project, library) == 2

    project.select("edit-copy", Selection.from_theme(library.theme_ids()[0]))
    assert resolver.affected_count(project, library) == 3


def test_theme_index_names_in_context(library) -> None:
    breeze = library.by_internal_name("breezish")
    assert breeze.names_in_context("Places") == {"folder"}
    assert breeze.names_in_context("Actions") == {"edit-copy"}
    assert "firefox" in breeze.names_in_context("Applications")
    assert breeze.names_in_context("Nonexistent") == set()
