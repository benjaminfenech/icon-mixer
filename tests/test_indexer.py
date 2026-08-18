from __future__ import annotations

from pathlib import Path

from icon_mixer.core import discovery, index_parser, indexer
from icon_mixer.core.library import Library


def test_indexes_every_icon(breeze_like: Path) -> None:
    theme = index_parser.load_theme(breeze_like)
    assert theme is not None
    index = indexer.build_index(theme, use_cache=False)

    assert "firefox" in index.entries
    assert "folder" in index.entries
    # firefox exists at 16, 22, 48 and 22@2x
    assert {(e.size, e.scale) for e in index.entries_for("firefox")} == {
        (16, 1),
        (22, 1),
        (48, 1),
        (22, 2),
    }


def test_symlink_alias_is_indexed_and_resolves(breeze_like: Path) -> None:
    theme = index_parser.load_theme(breeze_like)
    assert theme is not None
    index = indexer.build_index(theme, use_cache=False)

    alias = index.best_entry("accessories-text-editor", 48)
    assert alias is not None
    assert alias.path.is_symlink()
    assert alias.resolve().name == "kwrite.svg"
    assert alias.resolve().is_file()


def test_index_ignores_non_icon_files(breeze_like: Path) -> None:
    (breeze_like / "icon-theme.cache").write_bytes(b"\x00")
    (breeze_like / "apps" / "48" / "notes.txt").write_text("hi", encoding="utf-8")
    (breeze_like / "apps" / "48" / "breeze-icons.rcc").write_bytes(b"\x00")

    theme = index_parser.load_theme(breeze_like)
    assert theme is not None
    index = indexer.build_index(theme, use_cache=False)
    assert "notes" not in index.entries
    assert "breeze-icons" not in index.entries
    assert "icon-theme" not in index.entries


def test_best_entry_prefers_exact_size(breeze_like: Path) -> None:
    theme = index_parser.load_theme(breeze_like)
    assert theme is not None
    index = indexer.build_index(theme, use_cache=False)

    assert index.best_entry("firefox", 16).directory.size == 16
    assert index.best_entry("firefox", 48).directory.size == 48
    # No 64px directory exists; the nearest (48) must be chosen.
    assert index.best_entry("firefox", 64).directory.size == 48


def test_best_entry_respects_scale(breeze_like: Path) -> None:
    theme = index_parser.load_theme(breeze_like)
    assert theme is not None
    index = indexer.build_index(theme, use_cache=False)
    entry = index.best_entry("firefox", 22, scale=2)
    assert entry is not None
    assert entry.scale == 2


def test_best_entry_filters_by_context(breeze_like: Path, tmp_path: Path) -> None:
    from tests.conftest import write_svg

    # Same name in two contexts — the caller must be able to disambiguate.
    write_svg(breeze_like / "places" / "48" / "firefox.svg", 48)
    theme = index_parser.load_theme(breeze_like)
    assert theme is not None
    index = indexer.build_index(theme, use_cache=False)

    assert index.best_entry("firefox", 48, context="Places").context == "Places"
    assert index.best_entry("firefox", 48, context="Applications").context == "Applications"


def test_cache_round_trips_and_invalidates(breeze_like: Path) -> None:
    theme = index_parser.load_theme(breeze_like)
    assert theme is not None

    first = indexer.build_index(theme, use_cache=True)
    second = indexer.build_index(theme, use_cache=True)
    assert second.names() == first.names()
    assert second.entries_for("firefox")[0].path.exists()

    from tests.conftest import write_svg

    write_svg(breeze_like / "apps" / "48" / "inkscape.svg", 48)
    refreshed = index_parser.load_theme(breeze_like)
    assert refreshed is not None
    third = indexer.build_index(refreshed, use_cache=True)
    assert "inkscape" in third.entries


def test_library_unions_names_and_lists_candidates(
    breeze_like: Path, kora_like: Path
) -> None:
    library = Library()
    library.add(index_parser.load_theme(breeze_like), use_cache=False)
    library.add(index_parser.load_theme(kora_like), use_cache=False)

    names = library.icon_names()
    assert "firefox" in names  # in both
    assert "thunderbird" in names  # kora only
    assert "edit-copy" in names  # breeze only

    candidates = library.candidates("firefox", 48)
    assert {index.theme.display_name for index, _ in candidates} == {"Breezish", "Korish"}

    assert [i.theme.display_name for i in library.providers("thunderbird")] == ["Korish"]


def test_library_resolves_through_inheritance(breeze_like: Path, kora_like: Path) -> None:
    library = Library()
    breeze = library.add(index_parser.load_theme(breeze_like), use_cache=False)
    kora = library.add(index_parser.load_theme(kora_like), use_cache=False)

    # edit-copy exists only in breezish, which korish inherits.
    assert kora.best_entry("edit-copy", 22) is None
    inherited = library.resolve_with_inheritance("edit-copy", kora.theme_id, 22)
    assert inherited is not None
    assert inherited.theme_id == breeze.theme_id


def test_library_reorder_changes_priority(breeze_like: Path, kora_like: Path) -> None:
    library = Library()
    breeze = library.add(index_parser.load_theme(breeze_like), use_cache=False)
    kora = library.add(index_parser.load_theme(kora_like), use_cache=False)

    library.reorder([kora.theme_id, breeze.theme_id])
    assert [i.theme.display_name for i in library] == ["Korish", "Breezish"]


def test_discovery_finds_themes_and_skips_cursors(
    theme_dir: Path, cursor_only_theme: Path
) -> None:
    themes = discovery.discover_themes([theme_dir])
    names = {t.display_name for t in themes}
    assert {"Breezish", "Korish", "Adwaitish"} <= names
    assert "Pointy" not in names


def test_discovery_user_dir_shadows_system_dir(tmp_path: Path, breeze_like: Path) -> None:
    from tests.conftest import write_svg

    user_root = tmp_path / "user-icons" / breeze_like.name
    write_svg(user_root / "apps" / "48" / "firefox.svg", 48)
    (user_root / "index.theme").write_text(
        "[Icon Theme]\nName=Breezish (user)\nDirectories=apps/48\n\n"
        "[apps/48]\nSize=48\nContext=Applications\nType=Fixed\n",
        encoding="utf-8",
    )

    themes = discovery.discover_themes([user_root.parent, breeze_like.parent])
    match = discovery.find_theme(breeze_like.name, themes)
    assert match is not None
    assert match.display_name == "Breezish (user)"


def test_resolve_inheritance_order(theme_dir: Path) -> None:
    themes = discovery.discover_themes([theme_dir])
    kora = discovery.find_theme("korish", themes)
    assert kora is not None
    chain = [t.internal_name for t in discovery.resolve_inheritance(kora, themes)]
    assert chain[:2] == ["korish", "breezish"]
