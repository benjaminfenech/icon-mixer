from __future__ import annotations

from pathlib import Path

import pytest

from icon_mixer.core.project import (
    ExportMode,
    MixProject,
    Selection,
    SelectionKind,
    slugify,
)


def test_selection_round_trip() -> None:
    sel = Selection.from_theme("/usr/share/icons/kora", context="Places")
    assert Selection.from_json(sel.to_json()) == sel

    loose = Selection.from_file("/home/me/custom.svg")
    assert Selection.from_json(loose.to_json()) == loose
    assert loose.is_file


def test_borrowed_selection_round_trip() -> None:
    sel = Selection.from_theme(
        "/usr/share/icons/breeze", source_name="system-switch-user"
    )
    assert sel.is_borrowed
    assert sel.resolved_name("switchuser") == "system-switch-user"
    assert Selection.from_json(sel.to_json()) == sel

    plain = Selection.from_theme("/usr/share/icons/breeze")
    assert not plain.is_borrowed
    assert plain.resolved_name("switchuser") == "switchuser"
    assert "source_name" not in plain.to_json()


def test_borrowed_and_plain_selections_are_distinct() -> None:
    project = MixProject()
    project.select("switchuser", Selection.from_theme("/a"))
    project.dirty = False

    project.select("switchuser", Selection.from_theme("/a", source_name="system-switch-user"))
    assert project.dirty
    assert project.selection_for("switchuser").source_name == "system-switch-user"


def test_project_tracks_dirty_state() -> None:
    project = MixProject()
    assert not project.dirty

    project.select("folder", Selection.from_theme("/a"))
    assert project.dirty
    project.dirty = False

    # Selecting the same thing again is not a change.
    project.select("folder", Selection.from_theme("/a"))
    assert not project.dirty

    project.select("folder", Selection.from_theme("/b"))
    assert project.dirty


def test_clear_selection_falls_back_to_base() -> None:
    project = MixProject()
    project.select("folder", Selection.from_theme("/a"))
    assert project.is_picked("folder")

    project.clear_selection("folder")
    assert not project.is_picked("folder")
    assert project.selection_for("folder") is None


def test_drop_source_removes_orphaned_selections() -> None:
    project = MixProject(sources=["/a", "/b"])
    project.select("folder", Selection.from_theme("/a"))
    project.select("firefox", Selection.from_theme("/b"))
    project.select("custom", Selection.from_file("/home/me/x.svg"))

    dropped = project.drop_source("/a")
    assert dropped == 1
    assert project.sources == ["/b"]
    assert not project.is_picked("folder")
    assert project.is_picked("firefox")
    assert project.is_picked("custom")  # loose files survive


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    project = MixProject(
        display_name="Benjamin's Mix",
        comment="Testing",
        base_theme_name="breeze",
        sources=["/usr/share/icons/breeze", "/usr/share/icons/kora"],
        export_mode=ExportMode.STANDALONE,
    )
    project.select("folder", Selection.from_theme("/usr/share/icons/kora", "Places"))
    project.select("custom-app", Selection.from_file("/home/me/logo.svg"))

    saved = project.save(tmp_path / "mix.json")
    assert saved.exists()
    assert not project.dirty

    loaded = MixProject.load(saved)
    assert loaded.display_name == "Benjamin's Mix"
    assert loaded.base_theme_name == "breeze"
    assert loaded.export_mode is ExportMode.STANDALONE
    assert loaded.sources == project.sources
    assert loaded.selections == project.selections
    assert loaded.selections["folder"].context == "Places"
    assert loaded.selections["custom-app"].kind is SelectionKind.FILE
    assert not loaded.dirty


def test_load_rejects_newer_format(tmp_path: Path) -> None:
    path = tmp_path / "future.json"
    path.write_text('{"version": 999, "display_name": "X"}', encoding="utf-8")
    with pytest.raises(ValueError, match="newer Icon Mixer"):
        MixProject.load(path)


def test_output_name_slugifies() -> None:
    assert slugify("Benjamin's Mix!") == "Benjamin-s-Mix"
    assert slugify("   ") == "my-mix"
    assert slugify("../../etc") == "etc"

    project = MixProject(display_name="Benjamin's Mix!")
    assert project.output_name == "Benjamin-s-Mix"

    project.theme_dir_name = "explicit-name"
    assert project.output_name == "explicit-name"


def test_default_output_dir_is_under_user_icons(isolated_xdg: Path) -> None:
    project = MixProject(display_name="Mix")
    target = project.default_output_dir()
    assert target.parent == isolated_xdg / "data" / "icons"
    assert target.name == "Mix"


def test_context_rules_round_trip(tmp_path: Path) -> None:
    project = MixProject(display_name="Ruled", base_theme_name="kora")
    project.set_context_rule("Status", "/usr/share/icons/breeze")
    project.set_context_rule("Actions", "/usr/share/icons/breeze")
    assert project.dirty
    assert project.rule_count() == 2
    assert project.context_rule("Status") == "/usr/share/icons/breeze"

    saved = project.save(tmp_path / "ruled.json")
    loaded = MixProject.load(saved)
    assert loaded.context_rules == project.context_rules


def test_setting_the_same_rule_is_not_a_change() -> None:
    project = MixProject()
    project.set_context_rule("Status", "/a")
    project.dirty = False
    project.set_context_rule("Status", "/a")
    assert not project.dirty
    project.set_context_rule("Status", "/b")
    assert project.dirty


def test_clear_context_rule() -> None:
    project = MixProject()
    project.set_context_rule("Status", "/a")
    project.dirty = False

    project.clear_context_rule("Status")
    assert project.dirty
    assert project.context_rule("Status") is None
    assert project.rule_count() == 0


def test_drop_source_removes_rules_pointing_at_it() -> None:
    project = MixProject(sources=["/a", "/b"])
    project.set_context_rule("Status", "/a")
    project.set_context_rule("Actions", "/b")

    project.drop_source("/a")
    assert project.context_rule("Status") is None
    assert project.context_rule("Actions") == "/b"
