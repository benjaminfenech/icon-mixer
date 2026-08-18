from __future__ import annotations

from pathlib import Path

from icon_mixer.core import index_parser
from icon_mixer.core.theme import DirType


def test_parses_breeze_style_layout(breeze_like: Path) -> None:
    theme = index_parser.load_theme(breeze_like)
    assert theme is not None
    assert theme.display_name == "Breezish"  # localised Name[de] must not win
    assert theme.comment == "A breeze-shaped test theme"
    assert theme.inherits == ["hicolor"]
    assert not theme.hidden

    by_path = {d.path: d for d in theme.directories}
    assert by_path["apps/48"].size == 48
    assert by_path["apps/48"].context == "Applications"
    assert by_path["apps/48"].type is DirType.FIXED
    assert by_path["actions/22"].context == "Actions"


def test_parses_scaled_directories(breeze_like: Path) -> None:
    theme = index_parser.load_theme(breeze_like)
    assert theme is not None
    hidpi = next(d for d in theme.directories if d.path == "apps/22@2x")
    assert (hidpi.size, hidpi.scale) == (22, 2)


def test_parses_kora_style_scalable_layout(kora_like: Path) -> None:
    theme = index_parser.load_theme(kora_like)
    assert theme is not None
    assert theme.inherits == ["breezish", "hicolor"]
    apps = next(d for d in theme.directories if d.path == "apps/scalable")
    assert apps.type is DirType.SCALABLE
    assert apps.effective_min == 16
    assert apps.effective_max == 512
    assert apps.matches(24)
    assert not apps.matches(1024)


def test_parses_adwaita_style_layout(adwaita_like: Path) -> None:
    theme = index_parser.load_theme(adwaita_like)
    assert theme is not None
    assert theme.hidden is True
    by_path = {d.path: d for d in theme.directories}
    assert by_path["16x16/apps"].context == "Applications"
    assert by_path["scalable/places"].type is DirType.SCALABLE
    assert by_path["symbolic/actions"].context == "Actions"


def test_infers_directories_when_index_missing(indexless_theme: Path) -> None:
    theme = index_parser.load_theme(indexless_theme)
    assert theme is not None
    assert theme.inferred_directories
    by_path = {d.path: d for d in theme.directories}
    assert by_path["apps/32"].size == 32
    assert by_path["apps/32"].context == "Applications"
    assert by_path["places/scalable"].type is DirType.SCALABLE
    assert by_path["places/scalable"].context == "Places"


def test_picks_up_directories_missing_from_index(breeze_like: Path) -> None:
    # A directory present on disk but absent from Directories= must still show up.
    from tests.conftest import write_svg

    write_svg(breeze_like / "devices" / "48" / "drive-harddisk.svg", 48)
    theme = index_parser.load_theme(breeze_like)
    assert theme is not None
    assert "devices/48" in {d.path for d in theme.directories}


def test_ignores_declared_directories_that_do_not_exist(breeze_like: Path) -> None:
    text = (breeze_like / "index.theme").read_text(encoding="utf-8")
    text = text.replace("Directories=apps/16", "Directories=apps/999,apps/16")
    (breeze_like / "index.theme").write_text(text, encoding="utf-8")

    theme = index_parser.load_theme(breeze_like)
    assert theme is not None
    assert "apps/999" not in {d.path for d in theme.directories}


def test_non_theme_directory_returns_none(tmp_path: Path) -> None:
    empty = tmp_path / "nothing"
    empty.mkdir()
    assert index_parser.load_theme(empty) is None


def test_infer_dir_from_path_variants() -> None:
    cases = {
        "apps/48": (48, 1, DirType.FIXED, "Applications"),
        "48x48/apps": (48, 1, DirType.FIXED, "Applications"),
        "apps/16@2x": (16, 2, DirType.FIXED, "Applications"),
        "apps/scalable": (None, 1, DirType.SCALABLE, "Applications"),
        "symbolic/actions": (None, 1, DirType.SCALABLE, "Actions"),
        "mimetypes/22": (22, 1, DirType.FIXED, "MimeTypes"),
    }
    for path, (size, scale, dtype, context) in cases.items():
        result = index_parser.infer_dir_from_path(path)
        assert result.type is dtype, path
        assert result.scale == scale, path
        assert result.context == context, path
        if size is not None:
            assert result.size == size, path


def test_render_index_round_trips(tmp_path: Path, breeze_like: Path) -> None:
    theme = index_parser.load_theme(breeze_like)
    assert theme is not None

    out = tmp_path / "generated"
    for directory in theme.directories:
        (out / directory.path).mkdir(parents=True, exist_ok=True)
        (out / directory.path / "folder.svg").write_text("<svg/>", encoding="utf-8")

    text = index_parser.render_index(
        name="My Mix",
        comment="Generated",
        directories=theme.directories,
        inherits=["breezish", "hicolor"],
        extra_header={"X-IconMixer-Generated": "true"},
    )
    (out / "index.theme").write_text(text, encoding="utf-8")

    reloaded = index_parser.load_theme(out)
    assert reloaded is not None
    assert reloaded.display_name == "My Mix"
    assert reloaded.inherits == ["breezish", "hicolor"]
    assert {d.path for d in reloaded.directories} == {d.path for d in theme.directories}

    hidpi = next(d for d in reloaded.directories if d.path == "apps/22@2x")
    assert (hidpi.size, hidpi.scale) == (22, 2)
    assert index_parser.read_header_value(out / "index.theme", "X-IconMixer-Generated") == "true"


def test_render_index_marks_scalable_bounds(tmp_path: Path, kora_like: Path) -> None:
    theme = index_parser.load_theme(kora_like)
    assert theme is not None
    text = index_parser.render_index(
        name="Scalable Mix",
        comment="",
        directories=theme.directories,
        inherits=[],
    )
    assert "Type=Scalable" in text
    assert "MinSize=16" in text
    assert "MaxSize=512" in text


def test_duplicate_keys_do_not_break_parsing(tmp_path: Path) -> None:
    root = tmp_path / "dupes"
    (root / "apps" / "48").mkdir(parents=True)
    (root / "apps" / "48" / "a.svg").write_text("<svg/>", encoding="utf-8")
    (root / "index.theme").write_text(
        "[Icon Theme]\nName=Dupes\nName=Dupes Again\nDirectories=apps/48\n\n"
        "[apps/48]\nSize=48\nSize=48\nContext=Applications\nType=Fixed\n",
        encoding="utf-8",
    )
    theme = index_parser.load_theme(root)
    assert theme is not None
    assert theme.display_name == "Dupes Again"  # last value wins, no crash
