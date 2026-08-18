from __future__ import annotations

from pathlib import Path

import pytest

from icon_mixer.core import exporter, index_parser
from icon_mixer.core.exporter import ExportCancelled, ExportError
from icon_mixer.core.library import Library
from icon_mixer.core.project import ExportMode, MixProject, Selection
from icon_mixer.core.theme import DirType, IconDir


@pytest.fixture
def library(breeze_like: Path, kora_like: Path) -> Library:
    lib = Library()
    lib.add(index_parser.load_theme(breeze_like), use_cache=False)
    lib.add(index_parser.load_theme(kora_like), use_cache=False)
    return lib


@pytest.fixture
def out_dir(isolated_xdg: Path) -> Path:
    return isolated_xdg / "data" / "icons" / "my-mix"


def test_canonical_dir_normalises_layouts() -> None:
    breeze_style = IconDir("apps/48", 48, context="Applications", type=DirType.FIXED)
    adwaita_style = IconDir("48x48/apps", 48, context="Applications", type=DirType.FIXED)
    kora_style = IconDir(
        "apps/scalable", 48, context="Applications", type=DirType.SCALABLE,
        min_size=16, max_size=512,
    )
    hidpi = IconDir("apps/22@2x", 22, scale=2, context="Applications", type=DirType.FIXED)

    assert exporter.canonical_dir(breeze_style).path == "apps/48"
    assert exporter.canonical_dir(adwaita_style).path == "apps/48"
    assert exporter.canonical_dir(kora_style).path == "apps/scalable"
    assert exporter.canonical_dir(hidpi).path == "apps/22@2x"

    scalable = exporter.canonical_dir(kora_style)
    assert scalable.type is DirType.SCALABLE
    assert (scalable.effective_min, scalable.effective_max) == (16, 512)


def test_sparse_export_writes_only_selections(library: Library, out_dir: Path) -> None:
    kora = library.by_internal_name("korish")
    project = MixProject(
        display_name="My Mix",
        base_theme_name="breezish",
        export_mode=ExportMode.SPARSE,
    )
    project.select("folder", Selection.from_theme(kora.theme_id))

    result = exporter.export(project, library, out_dir, update_icon_cache=False)

    assert result.icons_written == 1
    assert (out_dir / "places" / "scalable" / "folder.svg").is_file()
    assert not (out_dir / "apps").exists()  # nothing else was picked
    assert not result.warnings

    theme = index_parser.load_theme(out_dir)
    assert theme is not None
    assert theme.display_name == "My Mix"
    assert theme.inherits == ["breezish", "hicolor"]


def test_sparse_export_copies_every_size_of_a_pick(library: Library, out_dir: Path) -> None:
    breeze = library.by_internal_name("breezish")
    project = MixProject(display_name="My Mix", base_theme_name="korish")
    project.select("firefox", Selection.from_theme(breeze.theme_id))

    exporter.export(project, library, out_dir, update_icon_cache=False)

    for size in (16, 22, 48):
        assert (out_dir / "apps" / str(size) / "firefox.svg").is_file()
    assert (out_dir / "apps" / "22@2x" / "firefox.svg").is_file()

    theme = index_parser.load_theme(out_dir)
    hidpi = next(d for d in theme.directories if d.path == "apps/22@2x")
    assert (hidpi.size, hidpi.scale) == (22, 2)


def test_export_resolves_symlink_aliases_to_real_files(
    library: Library, out_dir: Path
) -> None:
    breeze = library.by_internal_name("breezish")
    project = MixProject(display_name="My Mix", base_theme_name="korish")
    project.select("accessories-text-editor", Selection.from_theme(breeze.theme_id))

    exporter.export(project, library, out_dir, update_icon_cache=False)

    written = out_dir / "apps" / "48" / "accessories-text-editor.svg"
    assert written.is_file()
    assert not written.is_symlink()  # copies, never links
    assert written.read_text(encoding="utf-8")


def test_export_renames_cross_theme_pick_to_selected_name(
    library: Library, out_dir: Path, kora_like: Path
) -> None:
    from .conftest import write_svg

    # Pick kora's "thunderbird" artwork to stand in for the name "firefox".
    write_svg(kora_like / "apps" / "scalable" / "thunderbird.svg")
    kora = library.by_internal_name("korish")

    project = MixProject(display_name="My Mix", base_theme_name="breezish")
    project.select("thunderbird", Selection.from_theme(kora.theme_id))
    exporter.export(project, library, out_dir, update_icon_cache=False)

    assert (out_dir / "apps" / "scalable" / "thunderbird.svg").is_file()


def test_borrowed_name_is_exported_under_the_target_name(
    library: Library, out_dir: Path
) -> None:
    # Kora has "thunderbird"; breezish does not have it under any name. Borrow
    # kora's artwork to stand in for the name "mail-client".
    kora = library.by_internal_name("korish")
    project = MixProject(display_name="My Mix", base_theme_name="breezish")
    project.select(
        "mail-client", Selection.from_theme(kora.theme_id, source_name="thunderbird")
    )

    result = exporter.export(project, library, out_dir, update_icon_cache=False)

    assert result.icons_written == 1
    assert not result.warnings
    written = out_dir / "apps" / "scalable" / "mail-client.svg"
    assert written.is_file()
    assert not (out_dir / "apps" / "scalable" / "thunderbird.svg").exists()


def test_borrowed_name_copies_every_size(library: Library, out_dir: Path) -> None:
    breeze = library.by_internal_name("breezish")
    project = MixProject(display_name="My Mix", base_theme_name="korish")
    project.select(
        "web-browser", Selection.from_theme(breeze.theme_id, source_name="firefox")
    )

    exporter.export(project, library, out_dir, update_icon_cache=False)

    for size in (16, 22, 48):
        assert (out_dir / "apps" / str(size) / "web-browser.svg").is_file()
    assert (out_dir / "apps" / "22@2x" / "web-browser.svg").is_file()


def test_borrowed_selection_beats_the_base_in_standalone(
    library: Library, out_dir: Path
) -> None:
    kora = library.by_internal_name("korish")
    project = MixProject(
        display_name="Full Mix",
        base_theme_name="breezish",
        export_mode=ExportMode.STANDALONE,
    )
    # breezish supplies apps/48/kwrite.svg; borrow kora's folder art instead.
    project.select("kwrite", Selection.from_theme(kora.theme_id, source_name="folder"))

    exporter.export(project, library, out_dir, update_icon_cache=False)

    assert (out_dir / "places" / "scalable" / "kwrite.svg").is_file()
    # The base theme's own kwrite must not also be written.
    assert not (out_dir / "apps" / "48" / "kwrite.svg").exists()


def test_borrowed_name_that_vanished_warns(library: Library, out_dir: Path) -> None:
    breeze = library.by_internal_name("breezish")
    project = MixProject(display_name="My Mix", base_theme_name="korish")
    project.select("firefox", Selection.from_theme(breeze.theme_id))
    project.select(
        "whatever", Selection.from_theme(breeze.theme_id, source_name="not-a-real-icon")
    )

    result = exporter.export(project, library, out_dir, update_icon_cache=False)

    assert result.icons_written == 1
    assert any("borrowed as 'not-a-real-icon'" in w for w in result.warnings)


def test_selection_context_narrows_what_is_copied(
    library: Library, out_dir: Path, breeze_like: Path
) -> None:
    from .conftest import write_svg

    write_svg(breeze_like / "places" / "48" / "firefox.svg", 48)
    library = Library()
    library.add(index_parser.load_theme(breeze_like), use_cache=False)
    breeze = library.by_internal_name("breezish")

    project = MixProject(display_name="My Mix", base_theme_name="hicolor")
    project.select("firefox", Selection.from_theme(breeze.theme_id, context="Places"))
    exporter.export(project, library, out_dir, update_icon_cache=False)

    assert (out_dir / "places" / "48" / "firefox.svg").is_file()
    assert not (out_dir / "apps").exists()


def test_standalone_export_flattens_the_inheritance_chain(
    library: Library, out_dir: Path
) -> None:
    kora = library.by_internal_name("korish")
    project = MixProject(
        display_name="Full Mix",
        base_theme_name="korish",  # korish inherits breezish
        export_mode=ExportMode.STANDALONE,
    )
    project.select("folder", Selection.from_theme(kora.theme_id))

    exporter.export(project, library, out_dir, update_icon_cache=False)

    # From korish itself.
    assert (out_dir / "apps" / "scalable" / "thunderbird.svg").is_file()
    # Inherited from breezish, which korish does not provide.
    assert (out_dir / "actions" / "22" / "edit-copy.svg").is_file()

    theme = index_parser.load_theme(out_dir)
    assert theme.inherits == ["hicolor"]  # self-contained: no base to fall back on


def test_standalone_selection_beats_the_base_theme(library: Library, out_dir: Path) -> None:
    kora = library.by_internal_name("korish")
    project = MixProject(
        display_name="Full Mix",
        base_theme_name="breezish",
        export_mode=ExportMode.STANDALONE,
    )
    project.select("folder", Selection.from_theme(kora.theme_id))

    exporter.export(project, library, out_dir, update_icon_cache=False)

    # Breezish supplies places/48/folder.svg; the korish pick is scalable.
    assert (out_dir / "places" / "scalable" / "folder.svg").is_file()
    assert not (out_dir / "places" / "48" / "folder.svg").exists()


def test_loose_file_selection_is_exported(library: Library, out_dir: Path, tmp_path: Path) -> None:
    from .conftest import write_svg

    loose = write_svg(tmp_path / "loose" / "custom.svg", 64)
    project = MixProject(display_name="My Mix", base_theme_name="breezish")
    project.select("my-app", Selection.from_file(loose, context="Applications"))

    exporter.export(project, library, out_dir, update_icon_cache=False)
    assert (out_dir / "apps" / "scalable" / "my-app.svg").is_file()


def test_category_rule_exports_the_whole_category(
    library: Library, out_dir: Path
) -> None:
    """The headline case: Kora base, but every Applications icon from Breezish."""
    breeze = library.by_internal_name("breezish")
    project = MixProject(display_name="My Mix", base_theme_name="korish")
    project.set_context_rule("Applications", breeze.theme_id)

    result = exporter.export(project, library, out_dir, update_icon_cache=False)

    # breezish has firefox and kwrite (plus the alias) under Applications.
    assert (out_dir / "apps" / "48" / "firefox.svg").is_file()
    assert (out_dir / "apps" / "16" / "firefox.svg").is_file()
    assert (out_dir / "apps" / "48" / "kwrite.svg").is_file()
    # Places is not ruled, so korish's folder is left to Inherits.
    assert not (out_dir / "places").exists()
    assert not result.warnings

    theme = index_parser.load_theme(out_dir)
    assert theme.inherits == ["korish", "hicolor"]


def test_rule_only_project_needs_no_individual_picks(
    library: Library, out_dir: Path
) -> None:
    breeze = library.by_internal_name("breezish")
    project = MixProject(display_name="My Mix", base_theme_name="korish")
    project.set_context_rule("Actions", breeze.theme_id)

    result = exporter.export(project, library, out_dir, update_icon_cache=False)

    assert result.icons_written == 1
    assert (out_dir / "actions" / "22" / "edit-copy.svg").is_file()


def test_explicit_pick_overrides_the_rule_on_export(
    library: Library, out_dir: Path
) -> None:
    breeze = library.by_internal_name("breezish")
    kora = library.by_internal_name("korish")

    project = MixProject(display_name="My Mix", base_theme_name="hicolor")
    project.set_context_rule("Applications", breeze.theme_id)
    # ...except firefox, which should come from korish's scalable directory.
    project.select("firefox", Selection.from_theme(kora.theme_id))

    exporter.export(project, library, out_dir, update_icon_cache=False)

    assert (out_dir / "apps" / "scalable" / "firefox.svg").is_file()
    assert not (out_dir / "apps" / "48" / "firefox.svg").exists()
    # kwrite is still supplied by the rule.
    assert (out_dir / "apps" / "48" / "kwrite.svg").is_file()


def test_rule_beats_the_base_theme_in_standalone(
    library: Library, out_dir: Path
) -> None:
    kora = library.by_internal_name("korish")
    project = MixProject(
        display_name="Full Mix",
        base_theme_name="breezish",
        export_mode=ExportMode.STANDALONE,
    )
    project.set_context_rule("Places", kora.theme_id)

    exporter.export(project, library, out_dir, update_icon_cache=False)

    # korish's scalable folder wins; breezish's places/48 version is not written.
    assert (out_dir / "places" / "scalable" / "folder.svg").is_file()
    assert not (out_dir / "places" / "48" / "folder.svg").exists()
    # Unruled categories still come from the base theme.
    assert (out_dir / "actions" / "22" / "edit-copy.svg").is_file()


def test_rule_for_a_theme_that_lacks_the_category_writes_nothing(
    library: Library, out_dir: Path
) -> None:
    kora = library.by_internal_name("korish")
    project = MixProject(display_name="My Mix", base_theme_name="breezish")
    project.set_context_rule("Actions", kora.theme_id)  # korish has no Actions

    with pytest.raises(ExportError, match="Nothing to export"):
        exporter.export(project, library, out_dir, update_icon_cache=False)


def test_export_warns_about_stale_selections(library: Library, out_dir: Path) -> None:
    project = MixProject(display_name="My Mix", base_theme_name="breezish")
    breeze = library.by_internal_name("breezish")
    project.select("firefox", Selection.from_theme(breeze.theme_id))
    project.select("gone", Selection.from_theme("/nowhere/at/all"))

    result = exporter.export(project, library, out_dir, update_icon_cache=False)
    assert result.icons_written == 1
    assert any("no longer loaded" in w for w in result.warnings)


def test_export_refuses_empty_project(library: Library, out_dir: Path) -> None:
    project = MixProject(display_name="Empty", base_theme_name="breezish")
    with pytest.raises(ExportError, match="Nothing to export"):
        exporter.export(project, library, out_dir, update_icon_cache=False)


def test_export_refuses_to_overwrite_foreign_theme(
    library: Library, out_dir: Path
) -> None:
    out_dir.mkdir(parents=True)
    (out_dir / "index.theme").write_text(
        "[Icon Theme]\nName=Somebody Else's Theme\n", encoding="utf-8"
    )
    breeze = library.by_internal_name("breezish")
    project = MixProject(display_name="My Mix", base_theme_name="korish")
    project.select("firefox", Selection.from_theme(breeze.theme_id))

    with pytest.raises(ExportError, match="did not create"):
        exporter.export(project, library, out_dir, update_icon_cache=False)
    # The foreign theme is untouched.
    assert "Somebody Else" in (out_dir / "index.theme").read_text(encoding="utf-8")


def test_export_overwrites_its_own_previous_output(library: Library, out_dir: Path) -> None:
    breeze = library.by_internal_name("breezish")
    kora = library.by_internal_name("korish")

    project = MixProject(display_name="My Mix", base_theme_name="korish")
    project.select("firefox", Selection.from_theme(breeze.theme_id))
    exporter.export(project, library, out_dir, update_icon_cache=False)
    assert (out_dir / "apps" / "48" / "firefox.svg").is_file()

    project.clear_selection("firefox")
    project.select("folder", Selection.from_theme(kora.theme_id))
    exporter.export(project, library, out_dir, update_icon_cache=False)

    assert (out_dir / "places" / "scalable" / "folder.svg").is_file()
    assert not (out_dir / "apps").exists()  # stale output was cleared out


def test_export_refuses_system_paths(library: Library) -> None:
    breeze = library.by_internal_name("breezish")
    project = MixProject(display_name="My Mix", base_theme_name="korish")
    project.select("firefox", Selection.from_theme(breeze.theme_id))

    for target in (Path("/usr/share/icons/my-mix"), Path("/tmp/my-mix")):
        with pytest.raises(ExportError, match="only writes inside your own icon"):
            exporter.export(project, library, target, update_icon_cache=False)
        assert not target.exists()


def test_export_refuses_home_root(library: Library) -> None:
    breeze = library.by_internal_name("breezish")
    project = MixProject(display_name="My Mix", base_theme_name="korish")
    project.select("firefox", Selection.from_theme(breeze.theme_id))

    # A theme directory dropped straight into $HOME is almost certainly a mistake.
    with pytest.raises(ExportError, match="only writes inside your own icon"):
        exporter.export(
            project, library, Path.home() / "my-mix", update_icon_cache=False
        )


def test_cancelling_leaves_nothing_behind(library: Library, out_dir: Path) -> None:
    breeze = library.by_internal_name("breezish")
    project = MixProject(display_name="My Mix", base_theme_name="korish")
    for name in ("firefox", "kwrite", "folder", "edit-copy"):
        project.select(name, Selection.from_theme(breeze.theme_id))

    calls = {"n": 0}

    def progress(done: int, total: int, message: str) -> bool:
        calls["n"] += 1
        return calls["n"] < 2  # cancel almost immediately

    with pytest.raises(ExportCancelled):
        exporter.export(
            project, library, out_dir, progress=progress, update_icon_cache=False
        )

    assert not out_dir.exists()
    assert not out_dir.with_name(out_dir.name + ".building").exists()


def test_generated_marker_identifies_our_output(library: Library, out_dir: Path) -> None:
    breeze = library.by_internal_name("breezish")
    project = MixProject(display_name="My Mix", base_theme_name="korish")
    project.select("firefox", Selection.from_theme(breeze.theme_id))
    exporter.export(project, library, out_dir, update_icon_cache=False)

    assert exporter.is_generated_theme(out_dir)
    assert not exporter.is_generated_theme(out_dir / "apps")
