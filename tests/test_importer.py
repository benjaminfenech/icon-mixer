from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from icon_mixer.core import importer, paths
from icon_mixer.core.importer import ImportError_

from .conftest import write_png, write_svg


def _make_tar(archive: Path, source_root: Path, prefix: str = "") -> Path:
    with tarfile.open(archive, "w:gz") as tf:
        for path in sorted(source_root.rglob("*")):
            arcname = f"{prefix}{path.relative_to(source_root)}" if prefix else str(
                path.relative_to(source_root)
            )
            tf.add(path, arcname=arcname)
    return archive


def test_import_folder_accepts_theme_root(breeze_like: Path) -> None:
    theme = importer.import_folder(breeze_like)
    assert theme.display_name == "Breezish"


def test_import_folder_finds_nested_theme(tmp_path: Path, breeze_like: Path) -> None:
    wrapper = tmp_path / "download"
    wrapper.mkdir()
    nested = wrapper / "breezish-1.0"
    nested.mkdir()
    for item in breeze_like.iterdir():
        target = nested / item.name
        if item.is_dir():
            import shutil

            shutil.copytree(item, target, symlinks=True)
        else:
            target.write_bytes(item.read_bytes())

    theme = importer.import_folder(wrapper)
    assert theme.display_name == "Breezish"


def test_import_folder_rejects_non_theme(tmp_path: Path) -> None:
    empty = tmp_path / "docs"
    empty.mkdir()
    (empty / "readme.txt").write_text("hi", encoding="utf-8")
    with pytest.raises(ImportError_, match="No icon theme found"):
        importer.import_folder(empty)


def test_import_tar_archive(tmp_path: Path, kora_like: Path) -> None:
    archive = _make_tar(tmp_path / "korish.tar.gz", kora_like, prefix="korish/")
    theme = importer.import_archive(archive)

    assert theme.display_name == "Korish"
    assert theme.root == paths.imported_themes_dir() / "korish"
    assert (theme.root / "index.theme").is_file()
    assert (theme.root / "apps" / "scalable" / "firefox.svg").is_file()
    # The wrapper directory must not survive.
    assert not (theme.root / "korish").exists()


def test_import_zip_archive(tmp_path: Path, kora_like: Path) -> None:
    archive = tmp_path / "korish.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for path in sorted(kora_like.rglob("*")):
            if path.is_file():
                zf.write(path, arcname=str(path.relative_to(kora_like)))

    theme = importer.import_archive(archive)
    assert theme.display_name == "Korish"
    assert (theme.root / "places" / "scalable" / "folder.svg").is_file()


def test_import_archive_refuses_duplicate_without_overwrite(
    tmp_path: Path, kora_like: Path
) -> None:
    archive = _make_tar(tmp_path / "korish.tar.gz", kora_like)
    importer.import_archive(archive)
    with pytest.raises(ImportError_, match="already been imported"):
        importer.import_archive(archive)

    theme = importer.import_archive(archive, overwrite=True)
    assert theme.display_name == "Korish"


def test_archive_path_traversal_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "evil.tar.gz"
    payload = tmp_path / "payload.svg"
    payload.write_text("<svg/>", encoding="utf-8")
    with tarfile.open(archive, "w:gz") as tf:
        tf.add(payload, arcname="../../../../tmp/icon-mixer-escape.svg")

    with pytest.raises(ImportError_, match="path traversal"):
        importer.import_archive(archive)
    assert not (paths.imported_themes_dir() / "evil").exists()
    assert not Path("/tmp/icon-mixer-escape.svg").exists()


def test_archive_absolute_path_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "abs.tar"
    body = b"<svg/>"
    # gettarinfo() strips leading slashes, so the member is built by hand to
    # reproduce what a hostile archive actually contains.
    with tarfile.open(archive, "w") as tf:
        info = tarfile.TarInfo("/etc/icon-mixer-escape.svg")
        info.size = len(body)
        tf.addfile(info, io.BytesIO(body))

    with pytest.raises(ImportError_, match="absolute path"):
        importer.import_archive(archive)


def test_zip_symlinks_are_skipped(tmp_path: Path, kora_like: Path) -> None:
    archive = tmp_path / "linky.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        for path in sorted(kora_like.rglob("*")):
            if path.is_file():
                zf.write(path, arcname=str(path.relative_to(kora_like)))
        info = zipfile.ZipInfo("apps/scalable/evil.svg")
        info.external_attr = (0xA1FF) << 16  # symlink mode bits
        zf.writestr(info, "/etc/passwd")

    theme = importer.import_archive(archive)
    assert not (theme.root / "apps" / "scalable" / "evil.svg").exists()


def test_archive_without_theme_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "docs.tar.gz"
    doc = tmp_path / "readme.txt"
    doc.write_text("nothing here", encoding="utf-8")
    with tarfile.open(archive, "w:gz") as tf:
        tf.add(doc, arcname="readme.txt")

    with pytest.raises(ImportError_, match="No icon theme found"):
        importer.import_archive(archive)
    assert not (paths.imported_themes_dir() / "docs").exists()


def test_add_loose_svg_creates_custom_theme(tmp_path: Path) -> None:
    source = write_svg(tmp_path / "loose" / "my-logo.svg", 64)
    destination = importer.add_loose_icon(source, "firefox", context="Applications")

    assert destination == importer.custom_theme_root() / "apps" / "scalable" / "firefox.svg"
    theme = importer.custom_theme()
    assert theme is not None
    assert theme.display_name == "Custom Icons"
    assert "apps/scalable" in {d.path for d in theme.directories}


def test_add_loose_png_uses_its_pixel_size(tmp_path: Path) -> None:
    source = write_png(tmp_path / "loose" / "tiny.png")  # 1x1
    destination = importer.add_loose_icon(source, "tiny-thing", context="Places")
    assert destination.parent.name == "1"
    assert destination.parent.parent.name == "places"

    theme = importer.custom_theme()
    assert theme is not None
    sizes = {d.size for d in theme.directories}
    assert 1 in sizes


def test_add_loose_icon_rejects_bad_names_and_types(tmp_path: Path) -> None:
    svg = write_svg(tmp_path / "loose" / "x.svg")
    with pytest.raises(ImportError_, match="not a valid icon name"):
        importer.add_loose_icon(svg, "../escape")

    doc = tmp_path / "loose" / "notes.pdf"
    doc.write_text("nope", encoding="utf-8")
    with pytest.raises(ImportError_, match="not a supported icon file"):
        importer.add_loose_icon(doc, "notes")


def test_remove_imported_refuses_outside_own_directory(kora_like: Path) -> None:
    with pytest.raises(ImportError_, match="was not imported by Icon Mixer"):
        importer.remove_imported(kora_like)
    assert kora_like.is_dir()


def test_remove_imported_deletes_extracted_theme(tmp_path: Path, kora_like: Path) -> None:
    archive = _make_tar(tmp_path / "korish.tar.gz", kora_like)
    theme = importer.import_archive(archive)
    importer.remove_imported(theme.root)
    assert not theme.root.exists()
