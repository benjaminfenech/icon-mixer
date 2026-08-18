"""The user's mix: which theme wins for each icon name, plus export settings.

Only *deltas* are stored. An icon name absent from :attr:`MixProject.selections`
falls through to the base theme, which keeps projects tiny even when the base
theme has 20 000 icons.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from . import paths

PROJECT_VERSION = 1


class ExportMode(str, Enum):
    SPARSE = "sparse"
    STANDALONE = "standalone"


class SelectionKind(str, Enum):
    THEME = "theme"
    FILE = "file"


@dataclass(frozen=True, slots=True)
class Selection:
    """Where one icon name should come from."""

    kind: SelectionKind
    #: Theme root path, for :attr:`SelectionKind.THEME`.
    source: str
    #: Restrict to one context when a name exists in several (e.g. Places vs Applications).
    context: str | None = None
    #: Borrow the artwork of a *different* icon name from that theme. Themes
    #: disagree about naming — Kora calls it ``switchuser`` where Breeze only
    #: ships ``system-switch-user`` — so a pick sometimes has to come from
    #: another name. The files are written out under the target name.
    source_name: str | None = None

    @classmethod
    def from_theme(
        cls,
        theme_root: str | Path,
        context: str | None = None,
        source_name: str | None = None,
    ) -> "Selection":
        return cls(
            kind=SelectionKind.THEME,
            source=str(theme_root),
            context=context,
            source_name=source_name,
        )

    @classmethod
    def from_file(cls, path: str | Path, context: str | None = None) -> "Selection":
        return cls(kind=SelectionKind.FILE, source=str(path), context=context)

    @property
    def is_file(self) -> bool:
        return self.kind is SelectionKind.FILE

    @property
    def is_borrowed(self) -> bool:
        """Whether this pick takes its artwork from a different icon name."""
        return self.source_name is not None

    def resolved_name(self, target: str) -> str:
        """The icon name to look up in the source theme."""
        return self.source_name or target

    def to_json(self) -> dict:
        data = {"kind": self.kind.value, "source": self.source}
        if self.context:
            data["context"] = self.context
        if self.source_name:
            data["source_name"] = self.source_name
        return data

    @classmethod
    def from_json(cls, data: dict) -> "Selection":
        return cls(
            kind=SelectionKind(data.get("kind", "theme")),
            source=data["source"],
            context=data.get("context") or None,
            source_name=data.get("source_name") or None,
        )


def slugify(text: str) -> str:
    """Turn a display name into a safe theme directory name."""
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", text.strip()).strip("-._")
    return slug or "my-mix"


@dataclass(slots=True)
class MixProject:
    """A saved mix. Serialises to a single JSON file."""

    display_name: str = "My Mix"
    comment: str = "Created with Icon Mixer"
    #: Directory name of the theme this mix falls back to (what ``Inherits=`` names).
    base_theme_name: str = ""
    #: Theme root paths in library (priority) order.
    sources: list[str] = field(default_factory=list)
    selections: dict[str, Selection] = field(default_factory=dict)
    #: ``Context -> theme root``: take every icon in that category from that
    #: theme. Stored as a rule rather than thousands of individual selections,
    #: so it stays small and keeps up when the theme is updated. An explicit
    #: entry in :attr:`selections` always wins over a rule.
    context_rules: dict[str, str] = field(default_factory=dict)
    export_mode: ExportMode = ExportMode.SPARSE
    #: Explicit output directory name; defaults to a slug of the display name.
    theme_dir_name: str = ""
    #: Path this project was last saved to, if any.
    file_path: Path | None = None
    dirty: bool = False

    # -- selections ---------------------------------------------------------

    def select(self, icon_name: str, selection: Selection) -> None:
        if self.selections.get(icon_name) != selection:
            self.selections[icon_name] = selection
            self.dirty = True

    def clear_selection(self, icon_name: str) -> None:
        if self.selections.pop(icon_name, None) is not None:
            self.dirty = True

    def selection_for(self, icon_name: str) -> Selection | None:
        return self.selections.get(icon_name)

    def is_picked(self, icon_name: str) -> bool:
        return icon_name in self.selections

    def selection_count(self) -> int:
        return len(self.selections)

    # -- category rules -----------------------------------------------------

    def set_context_rule(self, context: str, theme_root: str | Path) -> None:
        """Take every icon in *context* from *theme_root*."""
        theme_root = str(theme_root)
        if self.context_rules.get(context) != theme_root:
            self.context_rules[context] = theme_root
            self.dirty = True

    def clear_context_rule(self, context: str) -> None:
        if self.context_rules.pop(context, None) is not None:
            self.dirty = True

    def context_rule(self, context: str) -> str | None:
        return self.context_rules.get(context)

    def rule_count(self) -> int:
        return len(self.context_rules)

    def drop_source(self, theme_root: str) -> int:
        """Forget a theme, plus every selection and rule pointing at it.

        Returns the number of individual selections that were dropped.
        """
        theme_root = str(theme_root)
        if theme_root in self.sources:
            self.sources.remove(theme_root)
            self.dirty = True

        orphans = [
            name
            for name, sel in self.selections.items()
            if sel.kind is SelectionKind.THEME and sel.source == theme_root
        ]
        for name in orphans:
            del self.selections[name]
        if orphans:
            self.dirty = True

        stale_rules = [c for c, root in self.context_rules.items() if root == theme_root]
        for context in stale_rules:
            del self.context_rules[context]
        if stale_rules:
            self.dirty = True

        return len(orphans)

    # -- naming -------------------------------------------------------------

    @property
    def output_name(self) -> str:
        return self.theme_dir_name or slugify(self.display_name)

    def default_output_dir(self) -> Path:
        return paths.user_icons_dir() / self.output_name

    # -- persistence --------------------------------------------------------

    def to_json(self) -> dict:
        return {
            "version": PROJECT_VERSION,
            "display_name": self.display_name,
            "comment": self.comment,
            "base_theme_name": self.base_theme_name,
            "theme_dir_name": self.theme_dir_name,
            "export_mode": self.export_mode.value,
            "sources": list(self.sources),
            "context_rules": dict(self.context_rules),
            "selections": {
                name: sel.to_json() for name, sel in sorted(self.selections.items())
            },
        }

    @classmethod
    def from_json(cls, data: dict) -> "MixProject":
        version = data.get("version", PROJECT_VERSION)
        if version > PROJECT_VERSION:
            raise ValueError(
                f"This project was saved by a newer Icon Mixer (format v{version})."
            )
        try:
            mode = ExportMode(data.get("export_mode", ExportMode.SPARSE.value))
        except ValueError:
            mode = ExportMode.SPARSE
        return cls(
            display_name=data.get("display_name", "My Mix"),
            comment=data.get("comment", ""),
            base_theme_name=data.get("base_theme_name", ""),
            theme_dir_name=data.get("theme_dir_name", ""),
            export_mode=mode,
            sources=list(data.get("sources", [])),
            context_rules=dict(data.get("context_rules") or {}),
            selections={
                name: Selection.from_json(raw)
                for name, raw in (data.get("selections") or {}).items()
            },
        )

    def save(self, path: Path | None = None) -> Path:
        target = Path(path) if path is not None else self.file_path
        if target is None:
            target = paths.projects_dir() / f"{slugify(self.display_name)}.json"
        paths.ensure_dir(target.parent)

        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(json.dumps(self.to_json(), indent=2), encoding="utf-8")
        tmp.replace(target)

        self.file_path = target
        self.dirty = False
        return target

    @classmethod
    def load(cls, path: Path) -> "MixProject":
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        project = cls.from_json(data)
        project.file_path = path
        project.dirty = False
        return project


def list_projects() -> list[Path]:
    directory = paths.projects_dir()
    if not directory.is_dir():
        return []
    return sorted(directory.glob("*.json"))
