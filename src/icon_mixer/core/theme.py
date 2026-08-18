"""Data model for freedesktop icon themes.

Themes on disk disagree wildly about layout — ``breeze`` uses ``apps/48``,
``kora`` uses ``apps/scalable``, ``Adwaita`` uses ``48x48/apps`` — so nothing
here assumes a layout. Directories come from ``index.theme`` (see
:mod:`icon_mixer.core.index_parser`) with a filesystem walk as fallback.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

#: File extensions we treat as icons, in descending order of preference.
ICON_EXTENSIONS = (".svg", ".svgz", ".png", ".xpm")

#: Files that live inside theme trees but are not icons.
NON_ICON_NAMES = frozenset({"index.theme", "icon-theme.cache"})
NON_ICON_EXTENSIONS = frozenset({".cache", ".rcc", ".sh", ".theme", ".txt", ".md"})


class DirType(str, Enum):
    """``Type=`` key of an icon directory."""

    FIXED = "Fixed"
    SCALABLE = "Scalable"
    THRESHOLD = "Threshold"

    @classmethod
    def parse(cls, raw: str | None) -> "DirType":
        if raw:
            for member in cls:
                if member.value.lower() == raw.strip().lower():
                    return member
        return cls.THRESHOLD  # spec default


#: Canonical ``Context=`` value -> conventional directory segment.
CONTEXT_TO_SEGMENT = {
    "actions": "actions",
    "animations": "animations",
    "applets": "applets",
    "applications": "apps",
    "categories": "categories",
    "devices": "devices",
    "emblems": "emblems",
    "emotes": "emotes",
    "filesystems": "filesystems",
    "international": "intl",
    "legacy": "legacy",
    "mimetypes": "mimetypes",
    "panel": "panel",
    "places": "places",
    "preferences": "preferences",
    "status": "status",
    "stock": "stock",
    "ui": "ui",
}

#: Directory segment -> canonical ``Context=`` value.
SEGMENT_TO_CONTEXT = {
    "actions": "Actions",
    "animations": "Animations",
    "applets": "Applets",
    "app": "Applications",
    "apps": "Applications",
    "applications": "Applications",
    "categories": "Categories",
    "devices": "Devices",
    "emblems": "Emblems",
    "emotes": "Emotes",
    "filesystems": "FileSystems",
    "intl": "International",
    "international": "International",
    "legacy": "Legacy",
    "mimetypes": "MimeTypes",
    "mimes": "MimeTypes",
    "mime": "MimeTypes",
    "panel": "Panel",
    "places": "Places",
    "preferences": "Preferences",
    "status": "Status",
    "stock": "Stock",
    "ui": "UI",
}

UNKNOWN_CONTEXT = "Other"


def normalise_context(raw: str | None) -> str:
    """Map a ``Context=`` value onto a canonical spelling."""
    if not raw:
        return UNKNOWN_CONTEXT
    key = raw.strip().lower().replace(" ", "")
    if key in CONTEXT_TO_SEGMENT:
        return SEGMENT_TO_CONTEXT[CONTEXT_TO_SEGMENT[key]]
    if key in SEGMENT_TO_CONTEXT:
        return SEGMENT_TO_CONTEXT[key]
    return raw.strip() or UNKNOWN_CONTEXT


def context_segment(context: str) -> str:
    """Directory segment to use for a context when writing a theme."""
    key = context.strip().lower().replace(" ", "")
    return CONTEXT_TO_SEGMENT.get(key, key or "other")


def is_icon_file(name: str) -> bool:
    if name in NON_ICON_NAMES or name.startswith("."):
        return False
    suffix = Path(name).suffix.lower()
    if suffix in NON_ICON_EXTENSIONS:
        return False
    return suffix in ICON_EXTENSIONS


def icon_name_of(filename: str) -> str:
    """``firefox.svg`` -> ``firefox``; ``foo.symbolic.png`` keeps its suffix."""
    return Path(filename).stem


@dataclass(frozen=True, slots=True)
class IconDir:
    """One icon directory declared by (or inferred for) a theme."""

    path: str  # relative to the theme root, e.g. "apps/48" or "48x48/apps"
    size: int
    scale: int = 1
    context: str = UNKNOWN_CONTEXT
    type: DirType = DirType.THRESHOLD
    min_size: int | None = None
    max_size: int | None = None
    threshold: int = 2

    @property
    def is_scalable(self) -> bool:
        return self.type is DirType.SCALABLE

    @property
    def effective_min(self) -> int:
        if self.type is DirType.FIXED:
            return self.size
        if self.type is DirType.SCALABLE:
            return self.min_size if self.min_size is not None else self.size
        return self.size - self.threshold

    @property
    def effective_max(self) -> int:
        if self.type is DirType.FIXED:
            return self.size
        if self.type is DirType.SCALABLE:
            return self.max_size if self.max_size is not None else self.size
        return self.size + self.threshold

    def matches(self, size: int, scale: int = 1) -> bool:
        """Whether this directory can serve an icon at the requested size."""
        if self.scale != scale:
            return False
        return self.effective_min <= size <= self.effective_max

    def size_distance(self, size: int, scale: int = 1) -> int:
        """How far this directory is from an ideal match — lower is better."""
        wanted = size * scale
        available = self.size * self.scale
        if self.is_scalable:
            if wanted < self.effective_min * self.scale:
                return self.effective_min * self.scale - wanted
            if wanted > self.effective_max * self.scale:
                return wanted - self.effective_max * self.scale
            return 0
        return abs(available - wanted)

    def sort_key(self) -> tuple:
        return (self.context, self.size, self.scale, self.path)


@dataclass(frozen=True, slots=True)
class IconEntry:
    """A single icon file inside a theme."""

    name: str
    path: Path
    directory: IconDir
    theme_id: str

    @property
    def extension(self) -> str:
        return self.path.suffix.lower()

    @property
    def is_scalable(self) -> bool:
        return self.extension in (".svg", ".svgz")

    @property
    def size(self) -> int:
        return self.directory.size

    @property
    def scale(self) -> int:
        return self.directory.scale

    @property
    def context(self) -> str:
        return self.directory.context

    def resolve(self) -> Path:
        """Follow symlink aliases (``accessories-text-editor.svg -> kwrite.svg``).

        Falls back to the link itself when the target is missing, so a broken
        alias degrades to a copy failure we can report rather than a crash.
        """
        try:
            return self.path.resolve(strict=True)
        except (OSError, RuntimeError):
            return self.path


@dataclass(slots=True)
class IconTheme:
    """A theme on disk, before its icons have been indexed."""

    root: Path
    internal_name: str  # the directory name, i.e. what Inherits= refers to
    display_name: str
    comment: str = ""
    inherits: list[str] = field(default_factory=list)
    directories: list[IconDir] = field(default_factory=list)
    hidden: bool = False
    example: str = ""
    #: True when directories were inferred from the tree rather than index.theme.
    inferred_directories: bool = False

    @property
    def theme_id(self) -> str:
        """Stable identity — the absolute path, since names collide across prefixes."""
        return str(self.root)

    @property
    def index_path(self) -> Path:
        return self.root / "index.theme"

    def contexts(self) -> list[str]:
        return sorted({d.context for d in self.directories})

    def sizes(self) -> list[int]:
        return sorted({d.size for d in self.directories})

    def __str__(self) -> str:  # pragma: no cover - debugging aid
        return f"{self.display_name} ({self.root})"
