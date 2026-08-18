"""Bringing themes into the library: folders, archives and loose image files."""

from __future__ import annotations

import os
import shutil
import struct
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import paths
from .index_parser import load_theme, render_index
from .theme import (
    ICON_EXTENSIONS,
    DirType,
    IconDir,
    IconTheme,
    context_segment,
    normalise_context,
)

ARCHIVE_SUFFIXES = (
    ".tar.gz",
    ".tgz",
    ".tar.xz",
    ".txz",
    ".tar.bz2",
    ".tbz2",
    ".tar",
    ".zip",
)

CUSTOM_THEME_DIR = "custom-icons"
CUSTOM_THEME_NAME = "Custom Icons"


class ImportError_(Exception):
    """Raised when an import cannot be completed. Message is user-facing."""


# ---------------------------------------------------------------------------
# folders
# ---------------------------------------------------------------------------


def import_folder(path: Path) -> IconTheme:
    """Load a theme from an arbitrary directory, without copying anything.

    Accepts either the theme root or a parent holding exactly one theme, which
    is what an unpacked download usually looks like.
    """
    path = Path(path).expanduser()
    if not path.is_dir():
        raise ImportError_(f"{path} is not a directory.")

    root = find_theme_root(path)
    if root is not None:
        theme = load_theme(root)
        if theme is not None:
            return theme

    raise ImportError_(
        f"No icon theme found in {path}. Expected an index.theme file or "
        "directories of icons such as apps/48 or 48x48/apps."
    )


def find_theme_root(root: Path, max_depth: int = 3) -> Path | None:
    """Find the actual theme directory in or under *root*.

    An ``index.theme`` is the strongest signal, so it is looked for first at
    every level. Without that a directory tree of icons still counts, but only
    *after* the search — otherwise a wrapper directory like ``korish-1.0/``
    would be mistaken for the theme itself, since the icons underneath it are
    still visible from above.
    """
    root = Path(root)

    def directories_under(path: Path) -> list[Path]:
        try:
            return sorted(
                (Path(e.path) for e in os.scandir(path) if e.is_dir()),
                key=lambda p: p.name,
            )
        except OSError:
            return []

    def breadth_first() -> list[Path]:
        order: list[Path] = []
        queue: list[tuple[Path, int]] = [(root, 0)]
        while queue:
            current, depth = queue.pop(0)
            if depth >= max_depth:
                continue
            for child in directories_under(current):
                if child.name.startswith("."):
                    continue
                order.append(child)
                queue.append((child, depth + 1))
        return order

    # 1. An index.theme is the strongest signal — look for one at every level
    #    before falling back, so a wrapper like `korish-1.0/` never wins over
    #    the real theme inside it.
    if (root / "index.theme").is_file() and load_theme(root) is not None:
        return root
    for candidate in breadth_first():
        if (candidate / "index.theme").is_file() and load_theme(candidate) is not None:
            return candidate

    # 2. No index anywhere: the root itself is the theme if it holds icon dirs.
    if load_theme(root) is not None:
        return root

    # 3. Otherwise the theme is an indexless directory somewhere below.
    for candidate in breadth_first():
        if load_theme(candidate) is not None:
            return candidate
    return None


# ---------------------------------------------------------------------------
# archives
# ---------------------------------------------------------------------------


def is_archive(path: Path) -> bool:
    name = Path(path).name.lower()
    return any(name.endswith(suffix) for suffix in ARCHIVE_SUFFIXES)


def _archive_stem(path: Path) -> str:
    name = Path(path).name
    for suffix in sorted(ARCHIVE_SUFFIXES, key=len, reverse=True):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return Path(name).stem


def _is_within(base: Path, target: Path) -> bool:
    try:
        target.relative_to(base)
    except ValueError:
        return False
    return True


def _safe_member_path(destination: Path, member_name: str) -> Path:
    """Validate an archive member name and return where it may be written.

    Rejects absolute paths, drive letters, and ``..`` traversal — an archive
    from the internet must never be able to write outside its own directory.
    """
    name = member_name.replace("\\", "/")
    if name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        raise ImportError_(f"Refusing to extract absolute path from archive: {member_name}")
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ImportError_(f"Refusing to extract path traversal from archive: {member_name}")
    target = destination.joinpath(*parts)
    if not _is_within(destination, target):
        raise ImportError_(f"Refusing to extract outside destination: {member_name}")
    return target


def _extract_zip(archive: Path, destination: Path) -> None:
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            target = _safe_member_path(destination, info.filename)
            # Zip stores unix mode in the high 16 bits; 0xA000 marks a symlink.
            mode = info.external_attr >> 16
            if mode & 0xF000 == 0xA000:
                continue  # skip symlinks entirely rather than validate targets
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)


def _extract_tar(archive: Path, destination: Path) -> None:
    with tarfile.open(archive) as tf:
        for member in tf.getmembers():
            _safe_member_path(destination, member.name)
        # `filter="data"` additionally strips setuid bits, device nodes and
        # absolute/escaping links; our own check above gives a clearer message.
        try:
            tf.extractall(destination, filter="data")
        except TypeError:  # Python < 3.12
            tf.extractall(destination)  # noqa: S202 - members validated above


def import_archive(
    archive: Path, *, name: str | None = None, overwrite: bool = False
) -> IconTheme:
    """Extract a theme archive into the app's imported-themes directory."""
    archive = Path(archive).expanduser()
    if not archive.is_file():
        raise ImportError_(f"{archive} is not a file.")
    if not is_archive(archive):
        raise ImportError_(
            f"{archive.name} is not a supported archive "
            f"({', '.join(ARCHIVE_SUFFIXES)})."
        )

    target_name = name or _archive_stem(archive)
    destination = paths.imported_themes_dir() / target_name
    if destination.exists():
        if not overwrite:
            raise ImportError_(
                f"A theme named '{target_name}' has already been imported. "
                "Remove it first or import under a different name."
            )
        shutil.rmtree(destination)

    staging = destination.with_name(destination.name + ".incoming")
    if staging.exists():
        shutil.rmtree(staging)
    paths.ensure_dir(staging)

    try:
        if archive.name.lower().endswith(".zip"):
            _extract_zip(archive, staging)
        else:
            _extract_tar(archive, staging)

        theme_root = find_theme_root(staging)
        if theme_root is None:
            raise ImportError_(f"No icon theme found inside {archive.name}.")

        if theme_root != staging:
            # Lift the theme out of its wrapper directory.
            theme_root.rename(destination)
            shutil.rmtree(staging, ignore_errors=True)
        else:
            staging.rename(destination)
    except ImportError_:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    except (OSError, tarfile.TarError, zipfile.BadZipFile) as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise ImportError_(f"Could not extract {archive.name}: {exc}") from exc

    theme = load_theme(destination)
    if theme is None:
        shutil.rmtree(destination, ignore_errors=True)
        raise ImportError_(f"No usable icons found inside {archive.name}.")
    return theme


# ---------------------------------------------------------------------------
# loose files
# ---------------------------------------------------------------------------


def _png_size(path: Path) -> int | None:
    """Read width from a PNG IHDR chunk, so loose PNGs land in the right size dir."""
    try:
        with open(path, "rb") as handle:
            header = handle.read(24)
    except OSError:
        return None
    if len(header) < 24 or header[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    width, height = struct.unpack(">II", header[16:24])
    return max(width, height) or None


def custom_theme_root() -> Path:
    return paths.imported_themes_dir() / CUSTOM_THEME_DIR


def _custom_dirs(root: Path) -> list[IconDir]:
    """Every icon directory currently present in the custom theme."""
    dirs: list[IconDir] = []
    for context_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        for size_dir in sorted(p for p in context_dir.iterdir() if p.is_dir()):
            rel = f"{context_dir.name}/{size_dir.name}"
            context = normalise_context(context_dir.name)
            if size_dir.name == "scalable":
                dirs.append(
                    IconDir(
                        path=rel,
                        size=128,
                        context=context,
                        type=DirType.SCALABLE,
                        min_size=8,
                        max_size=512,
                    )
                )
            else:
                try:
                    size = int(size_dir.name)
                except ValueError:
                    continue
                dirs.append(
                    IconDir(path=rel, size=size, context=context, type=DirType.FIXED)
                )
    return dirs


def _rewrite_custom_index(root: Path) -> None:
    dirs = _custom_dirs(root)
    text = render_index(
        name=CUSTOM_THEME_NAME,
        comment="Icons added by hand in Icon Mixer",
        directories=dirs,
        inherits=["hicolor"],
        example="folder",
        extra_header={"X-IconMixer-Custom": "true"},
    )
    (root / "index.theme").write_text(text, encoding="utf-8")


def add_loose_icon(
    source: Path, icon_name: str, context: str = "Applications"
) -> Path:
    """Copy a single image into the built-in "Custom Icons" theme.

    Loose files become a real theme so they flow through browsing, selection
    and export using exactly the same code paths as any imported theme.
    """
    source = Path(source).expanduser()
    if not source.is_file():
        raise ImportError_(f"{source} is not a file.")
    suffix = source.suffix.lower()
    if suffix not in ICON_EXTENSIONS:
        raise ImportError_(
            f"{source.name} is not a supported icon file "
            f"({', '.join(ICON_EXTENSIONS)})."
        )
    icon_name = icon_name.strip()
    if not icon_name or "/" in icon_name or icon_name.startswith("."):
        raise ImportError_(f"'{icon_name}' is not a valid icon name.")

    root = paths.ensure_dir(custom_theme_root())
    segment = context_segment(normalise_context(context))

    if suffix in (".svg", ".svgz"):
        size_dir = "scalable"
    else:
        width = _png_size(source)
        size_dir = str(width) if width else "48"

    destination = paths.ensure_dir(root / segment / size_dir) / f"{icon_name}{suffix}"
    shutil.copyfile(source, destination)
    _rewrite_custom_index(root)
    return destination


def custom_theme() -> IconTheme | None:
    """The custom-icons theme, or ``None`` if nothing has been added yet."""
    root = custom_theme_root()
    if not root.is_dir():
        return None
    return load_theme(root)


@dataclass(slots=True)
class ImportResult:
    theme: IconTheme
    message: str


def import_any(path: Path) -> ImportResult:
    """Import a folder or an archive, whichever *path* turns out to be."""
    path = Path(path).expanduser()
    if path.is_dir():
        theme = import_folder(path)
        return ImportResult(theme, f"Imported '{theme.display_name}' from {path}.")
    theme = import_archive(path)
    return ImportResult(theme, f"Extracted '{theme.display_name}' from {path.name}.")


def remove_imported(theme_root: Path) -> None:
    """Delete an extracted theme. Refuses anything outside our own directory."""
    theme_root = Path(theme_root).resolve()
    base = paths.imported_themes_dir().resolve()
    if not _is_within(base, theme_root) or theme_root == base:
        raise ImportError_(
            f"{theme_root} was not imported by Icon Mixer, so it will not be deleted. "
            "Remove it from the list instead."
        )
    shutil.rmtree(theme_root, ignore_errors=True)
