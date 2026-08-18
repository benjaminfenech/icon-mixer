"""Finding icon themes installed on the system."""

from __future__ import annotations

import os
from pathlib import Path

from . import paths
from .index_parser import load_theme
from .theme import IconTheme

#: Theme directories that are never icon themes worth showing.
_SKIP_NAMES = frozenset({"default"})


def _looks_like_cursor_theme(root: Path) -> bool:
    """A directory holding only ``cursors*/`` subdirectories is a cursor theme.

    Breeze ships both ``cursors/`` (XCursor binaries) and ``cursors_scalable/``
    (SVG sources) — the latter would otherwise be mistaken for icon directories.
    """
    try:
        children = [e.name for e in os.scandir(root) if e.is_dir()]
    except OSError:
        return False
    return bool(children) and all(name.startswith("cursors") for name in children)


def scan_directory(directory: Path) -> list[IconTheme]:
    """Load every theme directly inside *directory*."""
    themes: list[IconTheme] = []
    try:
        entries = sorted(os.scandir(directory), key=lambda e: e.name.lower())
    except OSError:
        return themes

    for entry in entries:
        if not entry.is_dir():
            continue
        if entry.name.startswith(".") or entry.name in _SKIP_NAMES:
            continue
        root = Path(entry.path)
        if _looks_like_cursor_theme(root):
            continue
        theme = load_theme(root)
        if theme is not None:
            themes.append(theme)
    return themes


def discover_themes(
    search_paths: list[Path] | None = None,
    *,
    include_hidden: bool = True,
    include_imported: bool = True,
) -> list[IconTheme]:
    """Discover installed themes, user directories shadowing system ones.

    Per the freedesktop spec a theme in ``~/.local/share/icons`` overrides a
    system theme of the same name, so the first occurrence in search order wins.
    """
    if search_paths is None:
        search_paths = paths.icon_search_paths()
        if include_imported:
            search_paths = [paths.imported_themes_dir(), *search_paths]

    found: dict[str, IconTheme] = {}
    for directory in search_paths:
        for theme in scan_directory(directory):
            if theme.hidden and not include_hidden:
                continue
            found.setdefault(theme.internal_name, theme)

    return sorted(found.values(), key=lambda t: t.display_name.lower())


def find_theme(internal_name: str, themes: list[IconTheme] | None = None) -> IconTheme | None:
    """Look up a theme by its directory name (what ``Inherits=`` refers to)."""
    for theme in themes if themes is not None else discover_themes():
        if theme.internal_name == internal_name:
            return theme
    return None


def resolve_inheritance(
    theme: IconTheme, themes: list[IconTheme] | None = None
) -> list[IconTheme]:
    """Expand a theme's ``Inherits`` chain, breadth-first, without duplicates.

    The theme itself is first. ``hicolor`` is appended as the implicit final
    fallback if it exists and isn't already present.
    """
    catalogue = themes if themes is not None else discover_themes()
    by_name = {t.internal_name: t for t in catalogue}

    chain: list[IconTheme] = [theme]
    seen = {theme.internal_name}
    queue = list(theme.inherits)

    while queue:
        name = queue.pop(0)
        if name in seen:
            continue
        seen.add(name)
        parent = by_name.get(name)
        if parent is None:
            continue
        chain.append(parent)
        queue.extend(parent.inherits)

    if "hicolor" not in seen and "hicolor" in by_name:
        chain.append(by_name["hicolor"])
    return chain
