"""The set of themes currently loaded into the app, and queries across them."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .indexer import ThemeIndex, build_index
from .theme import IconEntry, IconTheme


@dataclass(slots=True)
class Library:
    """Every imported theme plus its index, in user-defined order.

    Order matters: it is the priority used when several themes offer the same
    icon and the user asks for a bulk assignment.
    """

    indexes: list[ThemeIndex] = field(default_factory=list)
    _by_id: dict[str, ThemeIndex] = field(default_factory=dict, repr=False)
    _names: list[str] | None = field(default=None, repr=False)
    _context_names: dict[str, set[str]] | None = field(default=None, repr=False)

    # -- membership ---------------------------------------------------------

    def add(self, theme: IconTheme, *, use_cache: bool = True) -> ThemeIndex:
        existing = self._by_id.get(theme.theme_id)
        if existing is not None:
            return existing
        index = build_index(theme, use_cache=use_cache)
        self.indexes.append(index)
        self._by_id[theme.theme_id] = index
        self._invalidate()
        return index

    def remove(self, theme_id: str) -> None:
        index = self._by_id.pop(theme_id, None)
        if index is not None:
            self.indexes.remove(index)
            self._invalidate()

    def reorder(self, theme_ids: list[str]) -> None:
        rank = {theme_id: i for i, theme_id in enumerate(theme_ids)}
        self.indexes.sort(key=lambda idx: rank.get(idx.theme_id, len(rank)))
        self._invalidate()

    def get(self, theme_id: str) -> ThemeIndex | None:
        return self._by_id.get(theme_id)

    def theme(self, theme_id: str) -> IconTheme | None:
        index = self._by_id.get(theme_id)
        return index.theme if index else None

    def by_internal_name(self, internal_name: str) -> ThemeIndex | None:
        for index in self.indexes:
            if index.theme.internal_name == internal_name:
                return index
        return None

    def __len__(self) -> int:
        return len(self.indexes)

    def __iter__(self):
        return iter(self.indexes)

    def __contains__(self, theme_id: object) -> bool:
        return theme_id in self._by_id

    # -- queries ------------------------------------------------------------

    def icon_names(self) -> list[str]:
        """Sorted union of icon names across every loaded theme (cached)."""
        if self._names is None:
            union: set[str] = set()
            for index in self.indexes:
                union.update(index.entries)
            self._names = sorted(union)
        return self._names

    def contexts(self) -> list[str]:
        found: set[str] = set()
        for index in self.indexes:
            found.update(index.theme.contexts())
        return sorted(found)

    def contexts_for(self, name: str) -> list[str]:
        found: set[str] = set()
        for index in self.indexes:
            found.update(index.contexts_for(name))
        return sorted(found)

    def names_in_context(self, context: str) -> set[str]:
        """Every icon name that appears in *context* in any theme.

        Built once and cached: filtering the browser by context otherwise costs
        a scan of every entry in every theme on each keystroke.
        """
        if self._context_names is None:
            mapping: dict[str, set[str]] = {}
            for index in self.indexes:
                for name, entries in index.entries.items():
                    for entry in entries:
                        mapping.setdefault(entry.context, set()).add(name)
            self._context_names = mapping
        return self._context_names.get(context, set())

    def _invalidate(self) -> None:
        self._names = None
        self._context_names = None

    def providers(self, name: str) -> list[ThemeIndex]:
        """Themes that supply *name*, in library order."""
        return [index for index in self.indexes if index.has(name)]

    def candidates(
        self, name: str, size: int = 48, scale: int = 1, context: str | None = None
    ) -> list[tuple[ThemeIndex, IconEntry]]:
        """One best entry per theme that provides *name*."""
        results: list[tuple[ThemeIndex, IconEntry]] = []
        for index in self.indexes:
            entry = index.best_entry(name, size, scale, context)
            if entry is not None:
                results.append((index, entry))
        return results

    def lookup(
        self,
        name: str,
        theme_id: str,
        size: int = 48,
        scale: int = 1,
        context: str | None = None,
    ) -> IconEntry | None:
        index = self._by_id.get(theme_id)
        if index is None:
            return None
        return index.best_entry(name, size, scale, context)

    def entries_for(self, name: str, theme_id: str) -> list[IconEntry]:
        index = self._by_id.get(theme_id)
        return index.entries_for(name) if index else []

    def resolve_with_inheritance(
        self,
        name: str,
        theme_id: str,
        size: int = 48,
        scale: int = 1,
        context: str | None = None,
    ) -> IconEntry | None:
        """Look *name* up in a theme, then walk its ``Inherits`` chain.

        This is what "what does the base theme actually show for this icon?"
        means in practice — kora inherits breeze, so most of what a user sees
        under kora comes from breeze.
        """
        index = self._by_id.get(theme_id)
        if index is None:
            return None
        entry = index.best_entry(name, size, scale, context)
        if entry is not None:
            return entry

        seen = {index.theme.internal_name}
        queue = list(index.theme.inherits) + ["hicolor"]
        while queue:
            parent_name = queue.pop(0)
            if parent_name in seen:
                continue
            seen.add(parent_name)
            parent = self.by_internal_name(parent_name)
            if parent is None:
                continue
            entry = parent.best_entry(name, size, scale, context)
            if entry is not None:
                return entry
            queue.extend(parent.theme.inherits)
        return None

    def theme_ids(self) -> list[str]:
        return [index.theme_id for index in self.indexes]

    def roots(self) -> list[Path]:
        return [index.theme.root for index in self.indexes]
