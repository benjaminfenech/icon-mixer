"""Synthetic theme fixtures mirroring the three layouts found in the wild.

Deliberately self-contained: tests must not depend on which themes happen to
be installed on the machine running them.
"""

from __future__ import annotations

import os
import textwrap
from pathlib import Path

import pytest

# Must be set before PySide6 is imported anywhere, so the UI tests can build
# real widgets without a display.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app

SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="{s}" height="{s}" '
    'viewBox="0 0 {s} {s}"><rect width="{s}" height="{s}" fill="#3daee9"/></svg>'
)

# A 1x1 transparent PNG.
PNG_BYTES = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
)


def write_svg(path: Path, size: int = 48) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(SVG.format(s=size), encoding="utf-8")
    return path


def write_png(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(PNG_BYTES)
    return path


@pytest.fixture
def breeze_like(tmp_path: Path) -> Path:
    """``<context>/<size>`` layout with a symlink alias, as Breeze uses."""
    root = tmp_path / "icons" / "breezish"
    for size in (16, 22, 48):
        write_svg(root / "apps" / str(size) / "firefox.svg", size)
        write_svg(root / "apps" / str(size) / "kwrite.svg", size)
    write_svg(root / "places" / "48" / "folder.svg", 48)
    write_svg(root / "actions" / "22" / "edit-copy.svg", 22)
    # HiDPI variant.
    write_svg(root / "apps" / "22@2x" / "firefox.svg", 44)

    alias = root / "apps" / "48" / "accessories-text-editor.svg"
    alias.symlink_to("kwrite.svg")

    (root / "index.theme").write_text(
        textwrap.dedent(
            """\
            [Icon Theme]
            Name=Breezish
            Name[de]=Breezisch
            Comment=A breeze-shaped test theme
            Inherits=hicolor
            Example=folder

            Directories=apps/16,apps/22,apps/48,places/48,actions/22
            ScaledDirectories=apps/22@2x

            [apps/16]
            Size=16
            Context=Applications
            Type=Fixed

            [apps/22]
            Size=22
            Context=Applications
            Type=Fixed

            [apps/48]
            Size=48
            Context=Applications
            Type=Fixed

            [apps/22@2x]
            Size=22
            Scale=2
            Context=Applications
            Type=Fixed

            [places/48]
            Size=48
            Context=Places
            Type=Fixed

            [actions/22]
            Size=22
            Context=Actions
            Type=Fixed
            """
        ),
        encoding="utf-8",
    )
    return root


@pytest.fixture
def kora_like(tmp_path: Path) -> Path:
    """``<context>/scalable`` layout inheriting another theme, as Kora uses."""
    root = tmp_path / "icons" / "korish"
    write_svg(root / "apps" / "scalable" / "firefox.svg")
    write_svg(root / "apps" / "scalable" / "thunderbird.svg")
    write_svg(root / "places" / "scalable" / "folder.svg")

    (root / "index.theme").write_text(
        textwrap.dedent(
            """\
            [Icon Theme]
            Name=Korish
            Comment=Kora-shaped test theme
            Inherits=breezish,hicolor
            Example=folder

            Directories=apps/scalable,places/scalable

            [apps/scalable]
            Size=48
            MinSize=16
            MaxSize=512
            Context=Applications
            Type=Scalable

            [places/scalable]
            Size=48
            MinSize=16
            MaxSize=512
            Context=Places
            Type=Scalable
            """
        ),
        encoding="utf-8",
    )
    return root


@pytest.fixture
def adwaita_like(tmp_path: Path) -> Path:
    """``<size>x<size>/<context>`` layout plus a symbolic tree, as Adwaita uses."""
    root = tmp_path / "icons" / "adwaitish"
    write_png(root / "16x16" / "apps" / "firefox.png")
    write_svg(root / "scalable" / "places" / "folder.svg")
    write_svg(root / "symbolic" / "actions" / "edit-copy-symbolic.svg", 16)

    (root / "index.theme").write_text(
        textwrap.dedent(
            """\
            [Icon Theme]
            Name=Adwaitish
            Hidden=true
            Example=folder

            Directories=16x16/apps,scalable/places,symbolic/actions

            [16x16/apps]
            Size=16
            Context=Applications
            Type=Fixed

            [scalable/places]
            Size=128
            MinSize=8
            MaxSize=512
            Context=Places
            Type=Scalable

            [symbolic/actions]
            Size=16
            MinSize=8
            MaxSize=512
            Context=Actions
            Type=Scalable
            """
        ),
        encoding="utf-8",
    )
    return root


@pytest.fixture
def indexless_theme(tmp_path: Path) -> Path:
    """An unpacked download with no ``index.theme`` — layout must be inferred."""
    root = tmp_path / "icons" / "naked"
    write_svg(root / "apps" / "32" / "gimp.svg", 32)
    write_svg(root / "places" / "scalable" / "folder.svg")
    return root


@pytest.fixture
def cursor_only_theme(tmp_path: Path) -> Path:
    root = tmp_path / "icons" / "pointy"
    (root / "cursors").mkdir(parents=True)
    (root / "cursors" / "left_ptr").write_bytes(b"\x00")
    # Breeze's cursor theme also ships SVG sources that must not be indexed.
    write_svg(root / "cursors_scalable" / "left_ptr" / "left_ptr.svg", 32)
    (root / "index.theme").write_text(
        "[Icon Theme]\nName=Pointy\nComment=Cursors\n", encoding="utf-8"
    )
    return root


@pytest.fixture
def theme_dir(breeze_like: Path, kora_like: Path, adwaita_like: Path) -> Path:
    """A directory containing all three fixture themes."""
    return breeze_like.parent


@pytest.fixture(autouse=True)
def isolated_xdg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep every test off the real ~/.cache and ~/.local/share."""
    home = tmp_path / "xdg"
    for var, sub in (
        ("XDG_DATA_HOME", "data"),
        ("XDG_CACHE_HOME", "cache"),
        ("XDG_CONFIG_HOME", "config"),
    ):
        target = home / sub
        target.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(var, str(target))
    return home
