"""Turning a :class:`MixProject` into a real icon theme on disk.

Source themes disagree about layout, so everything is **normalised** into one
canonical shape on the way out — that is what lets icons taken from Breeze,
Kora and Adwaita coexist in a single theme:

    <out>/<context>/<size>/<name>.<ext>      e.g. apps/48/firefox.svg
    <out>/<context>/scalable/<name>.svg      e.g. places/scalable/folder.svg
    <out>/<context>/<size>@2x/<name>.<ext>   HiDPI variants

Whether an icon lands in a sized or a scalable directory follows the *source
directory's* ``Type``, not the file extension: Breeze ships hand-tuned SVGs per
size, and collapsing those into one scalable directory would both lose detail
and collide on filenames.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import paths, resolver
from .index_parser import read_header_value, render_index
from .indexer import ThemeIndex
from .library import Library
from .project import ExportMode, MixProject, Selection, SelectionKind
from .theme import DirType, IconDir, IconEntry, context_segment

#: Written into generated index.theme files so we can recognise our own output
#: and refuse to overwrite themes we did not create.
MARKER_KEY = "X-IconMixer-Generated"

#: ``callback(done, total, message) -> keep_going``
ProgressCallback = Callable[[int, int, str], bool]


class ExportError(Exception):
    """Raised when an export cannot proceed. Message is user-facing."""


class ExportCancelled(Exception):
    """Raised when the progress callback asked to stop."""


@dataclass(slots=True)
class ExportResult:
    output_dir: Path
    files_written: int = 0
    icons_written: int = 0
    directories: int = 0
    warnings: list[str] = field(default_factory=list)
    cache_updated: bool = False


# ---------------------------------------------------------------------------
# layout normalisation
# ---------------------------------------------------------------------------


def canonical_dir(source: IconDir) -> IconDir:
    """Map a source icon directory onto this theme's canonical layout."""
    segment = context_segment(source.context)
    scale_suffix = f"@{source.scale}x" if source.scale != 1 else ""

    if source.type is DirType.SCALABLE:
        path = f"{segment}/scalable{scale_suffix}"
        return IconDir(
            path=path,
            size=source.size,
            scale=source.scale,
            context=source.context,
            type=DirType.SCALABLE,
            min_size=source.effective_min,
            max_size=source.effective_max,
        )

    path = f"{segment}/{source.size}{scale_suffix}"
    return IconDir(
        path=path,
        size=source.size,
        scale=source.scale,
        context=source.context,
        type=source.type,
        threshold=source.threshold,
    )


def _merge_dir(known: dict[str, IconDir], candidate: IconDir) -> IconDir:
    """Register a destination directory, widening scalable bounds on collision."""
    existing = known.get(candidate.path)
    if existing is None:
        known[candidate.path] = candidate
        return candidate
    if candidate.type is DirType.SCALABLE and existing.type is DirType.SCALABLE:
        merged = IconDir(
            path=existing.path,
            size=existing.size,
            scale=existing.scale,
            context=existing.context,
            type=DirType.SCALABLE,
            min_size=min(existing.effective_min, candidate.effective_min),
            max_size=max(existing.effective_max, candidate.effective_max),
        )
        known[existing.path] = merged
        return merged
    return existing


# ---------------------------------------------------------------------------
# planning
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class _Copy:
    source: Path
    relative_dir: str
    filename: str


def _entries_for_selection(
    library: Library, name: str, selection: Selection
) -> tuple[list[IconEntry], list[Path], str | None]:
    """Resolve one selection into source entries, loose files and any warning."""
    if selection.kind is SelectionKind.FILE:
        path = Path(selection.source)
        if not path.is_file():
            return [], [], f"'{name}': file no longer exists ({path})."
        return [], [path], None

    index = library.get(selection.source)
    if index is None:
        return [], [], f"'{name}': source theme is no longer loaded ({selection.source})."

    lookup_name = selection.resolved_name(name)
    entries = index.entries_for(lookup_name)
    if selection.context:
        scoped = [e for e in entries if e.context == selection.context]
        if scoped:
            entries = scoped
    if not entries:
        borrowed = f" (borrowed as '{lookup_name}')" if selection.is_borrowed else ""
        return (
            [],
            [],
            f"'{name}'{borrowed}: not found in {index.theme.display_name} any more.",
        )
    return entries, [], None


def _plan_entry(
    entry: IconEntry, directories: dict[str, IconDir], name: str | None = None
) -> _Copy:
    destination = _merge_dir(directories, canonical_dir(entry.directory))
    filename = f"{name}{entry.path.suffix}" if name else entry.path.name
    return _Copy(source=entry.resolve(), relative_dir=destination.path, filename=filename)


def _plan_loose_file(
    path: Path, name: str, context: str, directories: dict[str, IconDir]
) -> _Copy:
    segment = context_segment(context)
    if path.suffix.lower() in (".svg", ".svgz"):
        directory = IconDir(
            path=f"{segment}/scalable",
            size=128,
            context=context,
            type=DirType.SCALABLE,
            min_size=8,
            max_size=512,
        )
    else:
        directory = IconDir(
            path=f"{segment}/48", size=48, context=context, type=DirType.FIXED
        )
    _merge_dir(directories, directory)
    return _Copy(source=path, relative_dir=directory.path, filename=f"{name}{path.suffix}")


def build_plan(
    project: MixProject, library: Library
) -> tuple[list[_Copy], dict[str, IconDir], list[str], int]:
    """Work out every file to copy, before touching the filesystem.

    Returns ``(copies, destination_directories, warnings, icon_count)``.
    """
    copies: list[_Copy] = []
    directories: dict[str, IconDir] = {}
    warnings: list[str] = []

    # Explicit picks plus everything a category rule supplies. Rules are stored
    # as one line in the project but can cover thousands of icons, so they are
    # expanded here rather than at pick time.
    overrides: dict[str, Selection] = {}
    for name in project.selections:
        overrides[name] = project.selections[name]
    for name in resolver.rule_covered_names(project, library):
        resolution = resolver.resolve(project, library, name)
        if resolution.selection is not None:
            overrides[name] = resolution.selection

    covered: set[str] = set()

    if project.export_mode == ExportMode.STANDALONE:
        # Lowest priority first so higher-priority themes overwrite: the base
        # theme's own inheritance chain is flattened in, since a self-contained
        # theme cannot rely on Inherits= to fill the gaps.
        for index in reversed(_standalone_chain(project, library)):
            for name, entries in index.entries.items():
                if name in overrides:
                    continue
                for entry in entries:
                    copies.append(_plan_entry(entry, directories))
                covered.add(name)

    for name in sorted(overrides):
        selection = overrides[name]
        entries, loose, warning = _entries_for_selection(library, name, selection)
        if warning:
            warnings.append(warning)
            continue
        for entry in entries:
            # Rename to the selected icon name so aliases and cross-theme picks
            # land under the name the user actually chose.
            copies.append(_plan_entry(entry, directories, name=name))
        for path in loose:
            context = selection.context or "Applications"
            copies.append(_plan_loose_file(path, name, context, directories))
        if entries or loose:
            covered.add(name)

    return copies, directories, warnings, len(covered)


def _standalone_chain(project: MixProject, library: Library) -> list[ThemeIndex]:
    """Base theme plus everything it inherits, highest priority first."""
    base = library.by_internal_name(project.base_theme_name)
    if base is None:
        return []

    chain: list[ThemeIndex] = [base]
    seen = {base.theme.internal_name}
    queue = list(base.theme.inherits)
    while queue:
        parent_name = queue.pop(0)
        if parent_name in seen or parent_name == "hicolor":
            continue
        seen.add(parent_name)
        parent = library.by_internal_name(parent_name)
        if parent is None:
            continue
        chain.append(parent)
        queue.extend(parent.theme.inherits)
    return chain


# ---------------------------------------------------------------------------
# write safety
# ---------------------------------------------------------------------------


def is_generated_theme(directory: Path) -> bool:
    """True when *directory* holds a theme this app wrote."""
    index = Path(directory) / "index.theme"
    if not index.is_file():
        return False
    return (read_header_value(index, MARKER_KEY) or "").strip().lower() == "true"


def check_output_dir(directory: Path) -> None:
    """Refuse targets that are unsafe to write to. Raises :class:`ExportError`."""
    directory = Path(directory).expanduser()
    if not directory.is_absolute():
        raise ExportError(f"{directory} is not an absolute path.")

    try:
        resolved_parent = directory.parent.resolve()
    except OSError as exc:
        raise ExportError(f"Cannot resolve {directory.parent}: {exc}") from exc

    home = Path.home().resolve()
    # System locations such as /usr/share/icons need root and are managed by the
    # package manager, so exports are confined to the user's own directories.
    allowed_roots = {home, paths.xdg_data_home().resolve()}
    if resolved_parent in allowed_roots or not any(
        resolved_parent.is_relative_to(root) for root in allowed_roots
    ):
        raise ExportError(
            f"Icon Mixer only writes inside your own icon directories, not {directory}. "
            f"Choose a location under {paths.user_icons_dir()}."
        )

    if directory.exists():
        if not directory.is_dir():
            raise ExportError(f"{directory} exists and is not a directory.")
        if any(directory.iterdir()) and not is_generated_theme(directory):
            raise ExportError(
                f"{directory} already contains a theme that Icon Mixer did not "
                "create. Refusing to overwrite it — pick a different name."
            )


# ---------------------------------------------------------------------------
# writing
# ---------------------------------------------------------------------------


def _report(callback: ProgressCallback | None, done: int, total: int, message: str) -> None:
    if callback is not None and not callback(done, total, message):
        raise ExportCancelled()


def export(
    project: MixProject,
    library: Library,
    output_dir: Path | None = None,
    *,
    progress: ProgressCallback | None = None,
    update_icon_cache: bool = True,
) -> ExportResult:
    """Write the project out as an icon theme.

    Everything is staged in a sibling ``.building`` directory and swapped into
    place at the end, so a failed or cancelled export never leaves a
    half-written theme where the desktop can pick it up.
    """
    destination = Path(output_dir) if output_dir else project.default_output_dir()
    destination = destination.expanduser()
    check_output_dir(destination)

    _report(progress, 0, 1, "Working out what to copy…")
    copies, directories, warnings, icon_count = build_plan(project, library)
    if not copies:
        raise ExportError(
            "Nothing to export — pick at least one icon, or choose a base theme "
            "and switch to a self-contained export."
        )

    staging = destination.with_name(destination.name + ".building")
    if staging.exists():
        shutil.rmtree(staging)
    paths.ensure_dir(staging)

    written = 0
    total = len(copies)
    try:
        made: set[str] = set()
        for i, item in enumerate(copies):
            if item.relative_dir not in made:
                paths.ensure_dir(staging / item.relative_dir)
                made.add(item.relative_dir)
            target = staging / item.relative_dir / item.filename
            try:
                shutil.copyfile(item.source, target)
                written += 1
            except OSError as exc:
                warnings.append(f"Could not copy {item.source}: {exc}")

            if i % 200 == 0 or i == total - 1:
                _report(progress, i + 1, total, f"Copying icons… ({i + 1}/{total})")

        inherits: list[str] = []
        if project.export_mode == ExportMode.SPARSE and project.base_theme_name:
            inherits.append(project.base_theme_name)
        if "hicolor" not in inherits:
            inherits.append("hicolor")

        index_text = render_index(
            name=project.display_name,
            comment=project.comment,
            directories=list(directories.values()),
            inherits=inherits,
            example="folder",
            extra_header={MARKER_KEY: "true"},
        )
        (staging / "index.theme").write_text(index_text, encoding="utf-8")

        _report(progress, total, total, "Installing theme…")
        if destination.exists():
            shutil.rmtree(destination)
        paths.ensure_dir(destination.parent)
        staging.rename(destination)
    except ExportCancelled:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    except OSError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise ExportError(f"Export failed: {exc}") from exc

    result = ExportResult(
        output_dir=destination,
        files_written=written,
        icons_written=icon_count,
        directories=len(directories),
        warnings=warnings,
    )
    if update_icon_cache:
        result.cache_updated = refresh_icon_cache(destination)
    return result


def refresh_icon_cache(directory: Path) -> bool:
    """Best-effort ``gtk-update-icon-cache`` run — GTK apps need it, KDE doesn't."""
    tool = shutil.which("gtk-update-icon-cache") or shutil.which("gtk4-update-icon-cache")
    if tool is None:
        return False
    try:
        completed = subprocess.run(  # noqa: S603 - fixed tool, no shell
            [tool, "--force", "--quiet", str(directory)],
            capture_output=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0
