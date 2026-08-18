"""Deciding where each icon comes from, in one place.

Precedence, highest first:

1. An explicit pick in :attr:`MixProject.selections`.
2. A category rule — "all Status icons from Breeze" — for a context the icon
   actually appears in, in the ruled theme.
3. The base theme (and whatever it inherits).

The browser preview and the exporter both go through here, so what you see in
the grid is what gets written.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .library import Library
from .project import MixProject, Selection


class Origin(str, Enum):
    SELECTION = "selection"
    RULE = "rule"
    BASE = "base"


@dataclass(frozen=True, slots=True)
class Resolution:
    """How one icon name was resolved."""

    selection: Selection | None
    origin: Origin
    #: The context whose rule applied, when :attr:`origin` is ``RULE``.
    rule_context: str | None = None

    @property
    def from_base(self) -> bool:
        return self.origin is Origin.BASE


_BASE = Resolution(selection=None, origin=Origin.BASE)


def resolve(project: MixProject, library: Library, name: str) -> Resolution:
    """Work out which theme supplies *name*, honouring picks then rules."""
    explicit = project.selections.get(name)
    if explicit is not None:
        return Resolution(selection=explicit, origin=Origin.SELECTION)

    for context, theme_root in project.context_rules.items():
        index = library.get(theme_root)
        if index is None:
            continue
        # The rule only bites when this theme really has the icon in that
        # category; otherwise the icon falls through to the base theme.
        if any(entry.context == context for entry in index.entries_for(name)):
            return Resolution(
                selection=Selection.from_theme(theme_root, context=context),
                origin=Origin.RULE,
                rule_context=context,
            )

    return _BASE


def rule_covered_names(project: MixProject, library: Library) -> set[str]:
    """Every icon name that a category rule would supply.

    Names with an explicit pick are excluded — that pick wins, and the exporter
    handles those separately.
    """
    covered: set[str] = set()
    for context, theme_root in project.context_rules.items():
        index = library.get(theme_root)
        if index is None:
            continue
        for name in index.names_in_context(context):
            if name not in project.selections:
                covered.add(name)
    return covered


def rule_size(library: Library, context: str, theme_root: str) -> int:
    """How many icons a rule would cover — shown next to each rule in the UI."""
    index = library.get(theme_root)
    return len(index.names_in_context(context)) if index else 0


def affected_count(project: MixProject, library: Library) -> int:
    """Total icons that differ from the base theme: picks plus rule coverage."""
    return len(project.selections) + len(rule_covered_names(project, library))
