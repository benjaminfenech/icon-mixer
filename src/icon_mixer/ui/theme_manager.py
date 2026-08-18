"""Dialog for importing, removing and prioritising the themes in the library."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core import discovery, importer, paths
from ..core.importer import ImportError_
from ..core.library import Library
from ..core.theme import IconTheme

ARCHIVE_FILTER = (
    "Icon theme archives (*.tar.gz *.tgz *.tar.xz *.txz *.tar.bz2 *.tbz2 *.tar *.zip)"
)


class InstalledThemePicker(QDialog):
    """Pick one or more themes that are already installed on the system."""

    def __init__(self, library: Library, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add installed themes")
        self.resize(460, 480)

        self._themes = [
            theme
            for theme in discovery.discover_themes()
            if theme.theme_id not in library
        ]

        self.list = QListWidget(self)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        for theme in self._themes:
            item = QListWidgetItem(f"{theme.display_name}  —  {theme.root}")
            item.setData(Qt.ItemDataRole.UserRole, theme)
            if theme.hidden:
                item.setToolTip("This theme is marked Hidden; it is usually a fallback.")
            self.list.addItem(item)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        if self._themes:
            layout.addWidget(QLabel("Select the themes to add to your library:", self))
        else:
            layout.addWidget(QLabel("Every installed theme is already loaded.", self))
        layout.addWidget(self.list, 1)
        layout.addWidget(buttons)

        self.list.itemDoubleClicked.connect(lambda _: self.accept())

    def chosen(self) -> list[IconTheme]:
        return [item.data(Qt.ItemDataRole.UserRole) for item in self.list.selectedItems()]


class ThemeManagerDialog(QDialog):
    """Manage the set of source themes and the order they are ranked in."""

    def __init__(self, library: Library, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Source themes")
        self.resize(640, 460)
        self._library = library
        self.changed = False
        #: Theme roots removed here, so the caller can drop their selections.
        self.removed_theme_ids: list[str] = []

        self._build_ui()
        self._reload()

    def _build_ui(self) -> None:
        self.list = QListWidget(self)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)

        self.add_installed = QPushButton("Add installed…", self)
        self.add_folder = QPushButton("Add folder…", self)
        self.add_archive = QPushButton("Add archive…", self)
        self.remove = QPushButton("Remove", self)
        self.up = QPushButton("Move up", self)
        self.down = QPushButton("Move down", self)

        side = QVBoxLayout()
        for button in (
            self.add_installed,
            self.add_folder,
            self.add_archive,
            self.remove,
        ):
            side.addWidget(button)
        side.addSpacing(12)
        side.addWidget(self.up)
        side.addWidget(self.down)
        side.addStretch(1)

        body = QHBoxLayout()
        body.addWidget(self.list, 1)
        body.addLayout(side)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=self)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        buttons.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.accept)

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Order sets priority when several themes offer the same icon.", self
            )
        )
        layout.addLayout(body, 1)
        layout.addWidget(buttons)

        self.add_installed.clicked.connect(self._on_add_installed)
        self.add_folder.clicked.connect(self._on_add_folder)
        self.add_archive.clicked.connect(self._on_add_archive)
        self.remove.clicked.connect(self._on_remove)
        self.up.clicked.connect(lambda: self._move(-1))
        self.down.clicked.connect(lambda: self._move(1))

    # -- helpers ------------------------------------------------------------

    def _reload(self, keep_row: int | None = None) -> None:
        row = keep_row if keep_row is not None else self.list.currentRow()
        self.list.clear()
        for index in self._library:
            theme = index.theme
            item = QListWidgetItem(
                f"{theme.display_name}  ({len(index.entries):,} icons)\n{theme.root}"
            )
            item.setData(Qt.ItemDataRole.UserRole, theme.theme_id)
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(min(max(row, 0), self.list.count() - 1))

    def _current_theme_id(self) -> str | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _add_theme(self, theme: IconTheme) -> None:
        if theme.theme_id in self._library:
            QMessageBox.information(
                self, "Already loaded", f"'{theme.display_name}' is already in the library."
            )
            return
        self._library.add(theme)
        self.changed = True
        self._reload(self.list.count())

    def _report(self, exc: Exception) -> None:
        QMessageBox.warning(self, "Import failed", str(exc))

    # -- actions ------------------------------------------------------------

    def _on_add_installed(self) -> None:
        picker = InstalledThemePicker(self._library, self)
        if picker.exec() != QDialog.DialogCode.Accepted:
            return
        for theme in picker.chosen():
            self._add_theme(theme)

    def _on_add_folder(self) -> None:
        directory = QFileDialog.getExistingDirectory(
            self, "Choose an icon theme folder", str(Path.home())
        )
        if not directory:
            return
        try:
            self._add_theme(importer.import_folder(Path(directory)))
        except ImportError_ as exc:
            self._report(exc)

    def _on_add_archive(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose an icon theme archive", str(Path.home()), ARCHIVE_FILTER
        )
        if not path:
            return
        try:
            self._add_theme(importer.import_archive(Path(path)))
        except ImportError_ as exc:
            if "already been imported" not in str(exc):
                self._report(exc)
                return
            answer = QMessageBox.question(
                self,
                "Replace imported theme?",
                f"{Path(path).name} has already been imported.\n\n"
                "Extract it again and replace the previous copy?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            try:
                self._add_theme(importer.import_archive(Path(path), overwrite=True))
            except ImportError_ as retry_exc:
                self._report(retry_exc)

    def _on_remove(self) -> None:
        theme_id = self._current_theme_id()
        if theme_id is None:
            return
        theme = self._library.theme(theme_id)
        row = self.list.currentRow()

        extracted = Path(theme_id).is_relative_to(paths.imported_themes_dir())
        message = f"Remove '{theme.display_name}' from the library?"
        if extracted:
            message += (
                "\n\nIt was extracted by Icon Mixer, so its files will be deleted too."
            )
        message += "\n\nAny icons picked from it will fall back to the base theme."

        if QMessageBox.question(self, "Remove theme", message) != QMessageBox.StandardButton.Yes:
            return

        self._library.remove(theme_id)
        self.removed_theme_ids.append(theme_id)
        if extracted:
            try:
                importer.remove_imported(Path(theme_id))
            except ImportError_ as exc:
                self._report(exc)
        self.changed = True
        self._reload(max(0, row - 1))

    def _move(self, delta: int) -> None:
        row = self.list.currentRow()
        target = row + delta
        if row < 0 or not 0 <= target < self.list.count():
            return
        order = self._library.theme_ids()
        order[row], order[target] = order[target], order[row]
        self._library.reorder(order)
        self.changed = True
        self._reload(target)
