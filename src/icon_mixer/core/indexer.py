"""Building a name -> files index for a theme, with an on-disk cache.

A single theme can hold 20 000+ files (breeze ships 19 888), so the walk is
done with :func:`os.scandir` and the result cached under
``$XDG_CACHE_HOME/icon-mixer/index``. The cache is keyed by the mtimes of the
theme's directories, so an upgraded theme re-indexes automatically.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from . import paths
from .theme import (
    ICON_EXTENSIONS,
    DirType,
    IconDir,
    IconEntry,
    IconTheme,
    icon_name_of,
    is_icon_file,
)

CACHE_VERSION = 3

_EXT_RANK = {ext: i for i, ext in enumerate(ICON_EXTENSIONS)}


@dataclass(slots=True)
class ThemeIndex:
    """Every icon in one theme, grouped by icon name."""

    theme: IconTheme
    entries: dict[str, list[IconEntry]] = field(default_factory=dict)
    _context_names: dict[str, set[str]] | None = field(default=None, repr=False)

    @property
    def theme_id(self) -> str:
        return self.theme.theme_id

    def names_in_context(self, context: str) -> set[str]:
        """Icon names this theme provides in *context*, built once and cached.

        Category rules ask this for every rule on every repaint, so the scan
        over ~50 000 entries must not be repeated.
        """
        if self._context_names is None:
            mapping: dict[str, set[str]] = {}
            for name, entries in self.entries.items():
                for entry in entries:
                    mapping.setdefault(entry.context, set()).add(name)
            self._context_names = mapping
        return self._context_names.get(context, set())

    def names(self) -> list[str]:
        return sorted(self.entries)

    def has(self, name: str) -> bool:
        return name in self.entries

    def entries_for(self, name: str) -> list[IconEntry]:
        return self.entries.get(name, [])

    def contexts_for(self, name: str) -> list[str]:
        return sorted({e.context for e in self.entries.get(name, [])})

    def best_entry(
        self, name: str, size: int = 48, scale: int = 1, context: str | None = None
    ) -> IconEntry | None:
        """Pick the file that best serves *name* at the requested size.

        Follows the spirit of the freedesktop lookup algorithm: exact matches
        first, then nearest size, preferring scalable directories and vector
        formats so upscaling stays sharp.
        """
        candidates = self.entries.get(name)
        if not candidates:
            return None
        if context:
            filtered = [e for e in candidates if e.context == context]
            if filtered:
                candidates = filtered

        def key(entry: IconEntry) -> tuple:
            directory = entry.directory
            exact = 0 if directory.matches(size, scale) else 1
            distance = directory.size_distance(size, scale)
            # Prefer a scalable source when nothing matches exactly.
            scalable_first = 0 if directory.is_scalable else 1
            return (
                exact,
                distance,
                scalable_first,
                _EXT_RANK.get(entry.extension, len(ICON_EXTENSIONS)),
                str(entry.path),
            )

        return min(candidates, key=key)

    def total_files(self) -> int:
        return sum(len(v) for v in self.entries.values())


def _fingerprint(theme: IconTheme) -> str:
    """Cheap identity for the cache: paths plus mtimes of every icon directory."""
    hasher = hashlib.sha256()
    hasher.update(f"v{CACHE_VERSION}\n{theme.root}\n".encode())
    try:
        hasher.update(str(theme.index_path.stat().st_mtime_ns).encode())
    except OSError:
        hasher.update(b"no-index")
    for directory in theme.directories:
        target = theme.root / directory.path if directory.path else theme.root
        try:
            mtime = target.stat().st_mtime_ns
        except OSError:
            mtime = 0
        hasher.update(f"\n{directory.path}:{mtime}".encode())
    return hasher.hexdigest()


def _cache_file(theme: IconTheme) -> Path:
    digest = hashlib.sha256(str(theme.root).encode()).hexdigest()[:16]
    return paths.cache_dir() / "index" / f"{theme.internal_name}-{digest}.json"


def _dir_to_json(directory: IconDir) -> dict:
    return {
        "path": directory.path,
        "size": directory.size,
        "scale": directory.scale,
        "context": directory.context,
        "type": directory.type.value,
        "min": directory.min_size,
        "max": directory.max_size,
        "threshold": directory.threshold,
    }


def _dir_from_json(data: dict) -> IconDir:
    return IconDir(
        path=data["path"],
        size=data["size"],
        scale=data.get("scale", 1),
        context=data.get("context", ""),
        type=DirType.parse(data.get("type")),
        min_size=data.get("min"),
        max_size=data.get("max"),
        threshold=data.get("threshold", 2),
    )


def _load_cache(theme: IconTheme, fingerprint: str) -> ThemeIndex | None:
    cache_path = _cache_file(theme)
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if payload.get("fingerprint") != fingerprint:
        return None

    try:
        directories = [_dir_from_json(d) for d in payload["dirs"]]
        index = ThemeIndex(theme=theme)
        for name, files in payload["icons"].items():
            index.entries[name] = [
                IconEntry(
                    name=name,
                    path=theme.root / directories[dir_i].path / filename
                    if directories[dir_i].path
                    else theme.root / filename,
                    directory=directories[dir_i],
                    theme_id=theme.theme_id,
                )
                for dir_i, filename in files
            ]
    except (KeyError, IndexError, TypeError):
        return None
    return index


def _save_cache(theme: IconTheme, fingerprint: str, index: ThemeIndex) -> None:
    dir_ids = {d.path: i for i, d in enumerate(theme.directories)}
    payload = {
        "fingerprint": fingerprint,
        "dirs": [_dir_to_json(d) for d in theme.directories],
        "icons": {
            name: [[dir_ids[e.directory.path], e.path.name] for e in entries]
            for name, entries in index.entries.items()
        },
    }
    cache_path = _cache_file(theme)
    try:
        paths.ensure_dir(cache_path.parent)
        tmp = cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        tmp.replace(cache_path)
    except OSError:
        pass  # a missing cache only costs time, never correctness


def build_index(theme: IconTheme, *, use_cache: bool = True) -> ThemeIndex:
    """Index every icon file in *theme*, using the disk cache when it is valid."""
    fingerprint = _fingerprint(theme)
    if use_cache:
        cached = _load_cache(theme, fingerprint)
        if cached is not None:
            return cached

    index = ThemeIndex(theme=theme)
    for directory in theme.directories:
        target = theme.root / directory.path if directory.path else theme.root
        try:
            scan = os.scandir(target)
        except OSError:
            continue
        with scan:
            for entry in scan:
                if entry.is_dir(follow_symlinks=False) or not is_icon_file(entry.name):
                    continue
                name = icon_name_of(entry.name)
                index.entries.setdefault(name, []).append(
                    IconEntry(
                        name=name,
                        path=Path(entry.path),
                        directory=directory,
                        theme_id=theme.theme_id,
                    )
                )

    if use_cache:
        _save_cache(theme, fingerprint, index)
    return index


def clear_cache() -> None:
    """Drop every cached index — exposed for troubleshooting."""
    cache_root = paths.cache_dir() / "index"
    try:
        for entry in os.scandir(cache_root):
            if entry.is_file():
                Path(entry.path).unlink(missing_ok=True)
    except OSError:
        pass
