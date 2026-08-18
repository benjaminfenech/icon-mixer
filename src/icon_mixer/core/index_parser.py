"""Reading and writing ``index.theme`` files.

Real-world theme index files break several assumptions a naive reader would
make: keys are case-sensitive and localised (``Name[de]``), duplicate keys
occur, and the ``Directories`` list is sometimes incomplete or missing
entirely. Everything here is defensive; when the index cannot be trusted we
fall back to walking the tree and inferring directory metadata from path
names.
"""

from __future__ import annotations

import configparser
import io
import re
import os
from pathlib import Path

from .theme import (
    UNKNOWN_CONTEXT,
    DirType,
    IconDir,
    IconTheme,
    SEGMENT_TO_CONTEXT,
    is_icon_file,
    normalise_context,
)

THEME_SECTION = "Icon Theme"

#: ``16x16``, ``16``, optionally with an ``@2x`` scale suffix.
_SIZE_RE = re.compile(r"^(\d+)(?:x\d+)?(?:@(\d+)x)?$", re.IGNORECASE)
_SCALE_SUFFIX_RE = re.compile(r"@(\d+)x$", re.IGNORECASE)

#: Size assumed for a scalable directory that does not declare one.
DEFAULT_SCALABLE_SIZE = 128
DEFAULT_SCALABLE_MIN = 8
DEFAULT_SCALABLE_MAX = 512


def _make_parser() -> configparser.ConfigParser:
    parser = configparser.ConfigParser(
        strict=False,  # duplicate keys/sections exist in the wild
        interpolation=None,  # '%' is literal in theme files
        delimiters=("=",),
        comment_prefixes=("#",),
    )
    parser.optionxform = str  # keys are case-sensitive per the desktop entry spec
    return parser


def _read_parser(path: Path) -> configparser.ConfigParser | None:
    parser = _make_parser()
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    try:
        parser.read_string(text, source=str(path))
    except configparser.Error:
        return None
    return parser


def _int(value: str | None, default: int | None = None) -> int | None:
    if value is None:
        return default
    try:
        return int(value.strip())
    except (ValueError, AttributeError):
        return default


def _split_list(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def parse_dir_section(rel_path: str, section: dict[str, str]) -> IconDir:
    """Build an :class:`IconDir` from one ``index.theme`` section."""
    dir_type = DirType.parse(section.get("Type"))
    size = _int(section.get("Size"))
    scale = _int(section.get("Scale"), 1) or 1

    if size is None:
        # Size is mandatory per spec but occasionally absent; recover from path.
        inferred = infer_dir_from_path(rel_path)
        size = inferred.size
        if scale == 1:
            scale = inferred.scale

    context = normalise_context(section.get("Context")) if section.get("Context") else None
    if not context or context == UNKNOWN_CONTEXT:
        context = infer_context_from_path(rel_path)

    min_size = _int(section.get("MinSize"))
    max_size = _int(section.get("MaxSize"))
    threshold = _int(section.get("Threshold"), 2) or 2

    if dir_type is DirType.SCALABLE:
        if min_size is None:
            min_size = DEFAULT_SCALABLE_MIN
        if max_size is None:
            max_size = DEFAULT_SCALABLE_MAX

    return IconDir(
        path=rel_path.strip("/"),
        size=size,
        scale=scale,
        context=context,
        type=dir_type,
        min_size=min_size,
        max_size=max_size,
        threshold=threshold,
    )


def infer_context_from_path(rel_path: str) -> str:
    """Guess a context from directory segments (``apps`` -> ``Applications``)."""
    for segment in reversed(rel_path.strip("/").split("/")):
        key = segment.lower()
        if key in SEGMENT_TO_CONTEXT:
            return SEGMENT_TO_CONTEXT[key]
        # "apps@2x" and similar decorated segments
        base = _SCALE_SUFFIX_RE.sub("", key)
        if base in SEGMENT_TO_CONTEXT:
            return SEGMENT_TO_CONTEXT[base]
    return UNKNOWN_CONTEXT


def infer_dir_from_path(rel_path: str) -> IconDir:
    """Derive size/scale/type/context purely from a directory path.

    Handles the three layouts seen in practice: ``apps/48``, ``48x48/apps``
    and ``apps/scalable``, plus ``@2x``/``@3x`` scale suffixes and GNOME's
    ``symbolic`` trees.
    """
    rel = rel_path.strip("/")
    segments = rel.split("/")

    size: int | None = None
    scale = 1
    scalable = False

    for segment in segments:
        lowered = segment.lower()
        if lowered in ("scalable", "symbolic"):
            scalable = True
            continue
        match = _SIZE_RE.match(lowered)
        if match:
            size = int(match.group(1))
            if match.group(2):
                scale = int(match.group(2))
            continue
        # Trailing scale suffix on a non-size segment, e.g. "scalable@2x".
        suffix = _SCALE_SUFFIX_RE.search(lowered)
        if suffix:
            scale = int(suffix.group(1))
            if _SCALE_SUFFIX_RE.sub("", lowered) in ("scalable", "symbolic"):
                scalable = True

    context = infer_context_from_path(rel)

    if scalable or size is None:
        return IconDir(
            path=rel,
            size=size if size is not None else DEFAULT_SCALABLE_SIZE,
            scale=scale,
            context=context,
            type=DirType.SCALABLE,
            min_size=DEFAULT_SCALABLE_MIN,
            max_size=DEFAULT_SCALABLE_MAX,
        )

    return IconDir(
        path=rel,
        size=size,
        scale=scale,
        context=context,
        type=DirType.FIXED,
    )


def _dir_has_icons(path: Path) -> bool:
    try:
        with os.scandir(path) as it:
            for entry in it:
                if not entry.is_dir() and is_icon_file(entry.name):
                    return True
    except OSError:
        return False
    return False


def walk_icon_dirs(root: Path, max_depth: int = 4) -> list[IconDir]:
    """Find every directory under *root* that directly contains icon files."""
    found: list[IconDir] = []
    root = Path(root)

    def descend(current: Path, depth: int) -> None:
        if depth > max_depth:
            return
        try:
            entries = sorted(os.scandir(current), key=lambda e: e.name)
        except OSError:
            return
        for entry in entries:
            if not entry.is_dir(follow_symlinks=False):
                continue
            # Cursor themes ship SVGs under cursors/ and cursors_scalable/;
            # they are not icons and would otherwise flood the index.
            if entry.name.startswith(".") or entry.name.startswith("cursors"):
                continue
            child = Path(entry.path)
            if _dir_has_icons(child):
                rel = child.relative_to(root).as_posix()
                found.append(infer_dir_from_path(rel))
            descend(child, depth + 1)

    if _dir_has_icons(root):
        # Some "themes" (notably hicolor overlays) drop icons at the top level.
        found.append(
            IconDir(
                path="",
                size=DEFAULT_SCALABLE_SIZE,
                context=UNKNOWN_CONTEXT,
                type=DirType.SCALABLE,
                min_size=DEFAULT_SCALABLE_MIN,
                max_size=DEFAULT_SCALABLE_MAX,
            )
        )
    descend(root, 1)
    return found


def load_theme(root: Path) -> IconTheme | None:
    """Load a theme from a directory, or ``None`` if it isn't one.

    A directory qualifies as a theme when it has an ``index.theme`` with an
    ``[Icon Theme]`` section, or when it simply contains icon directories —
    the latter covers unpacked downloads with a missing index.
    """
    root = Path(root)
    if not root.is_dir():
        return None

    parser = _read_parser(root / "index.theme")
    declared: list[IconDir] = []
    display_name = root.name
    comment = ""
    inherits: list[str] = []
    hidden = False
    example = ""

    if parser is not None and parser.has_section(THEME_SECTION):
        head = parser[THEME_SECTION]
        display_name = (head.get("Name") or root.name).strip() or root.name
        comment = (head.get("Comment") or "").strip()
        inherits = _split_list(head.get("Inherits"))
        hidden = (head.get("Hidden") or "").strip().lower() == "true"
        example = (head.get("Example") or "").strip()

        listed = _split_list(head.get("Directories")) + _split_list(
            head.get("ScaledDirectories")
        )
        seen: set[str] = set()
        for rel in listed:
            rel = rel.strip("/")
            if rel in seen:
                continue
            seen.add(rel)
            if not (root / rel).is_dir():
                continue  # declared but not shipped
            section = dict(parser[rel]) if parser.has_section(rel) else {}
            declared.append(parse_dir_section(rel, section))

    inferred = False
    if not declared:
        declared = walk_icon_dirs(root)
        inferred = True
    else:
        # Pick up directories that exist but were left out of Directories=.
        known = {d.path for d in declared}
        for extra in walk_icon_dirs(root):
            if extra.path not in known:
                declared.append(extra)
                inferred = True

    if not declared:
        return None

    declared.sort(key=IconDir.sort_key)
    return IconTheme(
        root=root,
        internal_name=root.name,
        display_name=display_name,
        comment=comment,
        inherits=inherits,
        directories=declared,
        hidden=hidden,
        example=example,
        inferred_directories=inferred,
    )


def render_index(
    *,
    name: str,
    comment: str,
    directories: list[IconDir],
    inherits: list[str],
    example: str = "folder",
    extra_header: dict[str, str] | None = None,
) -> str:
    """Serialise an ``index.theme`` for a generated theme."""
    directories = sorted(directories, key=IconDir.sort_key)
    out = io.StringIO()
    out.write(f"[{THEME_SECTION}]\n")
    out.write(f"Name={name}\n")
    if comment:
        out.write(f"Comment={comment}\n")
    if example:
        out.write(f"Example={example}\n")
    if inherits:
        out.write(f"Inherits={','.join(inherits)}\n")

    plain = [d for d in directories if d.scale == 1]
    scaled = [d for d in directories if d.scale != 1]
    out.write(f"Directories={','.join(d.path for d in plain)}\n")
    if scaled:
        out.write(f"ScaledDirectories={','.join(d.path for d in scaled)}\n")

    for key, value in (extra_header or {}).items():
        out.write(f"{key}={value}\n")

    for entry in directories:
        out.write(f"\n[{entry.path}]\n")
        out.write(f"Size={entry.size}\n")
        if entry.scale != 1:
            out.write(f"Scale={entry.scale}\n")
        if entry.context and entry.context != UNKNOWN_CONTEXT:
            out.write(f"Context={entry.context}\n")
        out.write(f"Type={entry.type.value}\n")
        if entry.type is DirType.SCALABLE:
            out.write(f"MinSize={entry.effective_min}\n")
            out.write(f"MaxSize={entry.effective_max}\n")
        elif entry.type is DirType.THRESHOLD:
            out.write(f"Threshold={entry.threshold}\n")

    return out.getvalue()


def read_header_value(index_path: Path, key: str) -> str | None:
    """Read a single ``[Icon Theme]`` key — used for the generated-by marker."""
    parser = _read_parser(index_path)
    if parser is None or not parser.has_section(THEME_SECTION):
        return None
    return parser[THEME_SECTION].get(key)
