"""XDG base directory helpers for Icon Mixer's own data."""

from __future__ import annotations

import os
from pathlib import Path

APP_DIR_NAME = "icon-mixer"


def _xdg(env_var: str, fallback: str) -> Path:
    value = os.environ.get(env_var)
    if value and os.path.isabs(value):
        return Path(value)
    return Path.home() / fallback


def xdg_data_home() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share")


def xdg_cache_home() -> Path:
    return _xdg("XDG_CACHE_HOME", ".cache")


def xdg_config_home() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config")


def data_dir() -> Path:
    """Where imported themes and projects live."""
    return xdg_data_home() / APP_DIR_NAME


def cache_dir() -> Path:
    """Where the theme index cache lives."""
    return xdg_cache_home() / APP_DIR_NAME


def config_dir() -> Path:
    return xdg_config_home() / APP_DIR_NAME


def projects_dir() -> Path:
    return data_dir() / "projects"


def imported_themes_dir() -> Path:
    """Themes imported from archives or loose files are unpacked here."""
    return data_dir() / "imported"


def user_icons_dir() -> Path:
    """The standard per-user icon theme directory — default export target."""
    return xdg_data_home() / "icons"


def icon_search_paths() -> list[Path]:
    """Directories searched for installed icon themes, most specific first.

    Mirrors the freedesktop icon theme spec: ``$HOME/.icons``, then
    ``$XDG_DATA_DIRS/icons``, with ``/usr/share/pixmaps`` deliberately excluded
    (it holds loose icons, not themes).
    """
    paths: list[Path] = [Path.home() / ".icons", user_icons_dir()]

    raw = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    for entry in raw.split(":"):
        if entry:
            paths.append(Path(entry) / "icons")

    seen: set[Path] = set()
    unique: list[Path] = []
    for path in paths:
        resolved = path.expanduser()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(resolved)
    return unique


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path
