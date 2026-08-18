"""Borrow another icon name's artwork for the icon being edited.

Themes disagree about naming: Kora ships ``switchuser`` while Breeze only has
``system-switch-user``. Without this, an icon that exists under a different name
elsewhere is simply unreachable. Search for the name that *does* have the
artwork you want, pick the theme, and it is exported under the target name.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtGui import QIcon

from ..core import search
from ..core.library import Library
from .icon_loader import IconLoader

SEARCH_DEBOUNCE_MS = 150
NAME_ICON_SIZE = 24
TILE_SIZE = 64

#: Searching 27 000 names is instant, but rendering a preview for each is not.
MAX_RESULTS = 400


class BorrowIconDialog(QDialog):
    """Choose ``(theme_id, icon_name)`` to stand in for the target icon."""

    chosen = Signal(str, str)  # theme_id, source icon name

    def __init__(
        self,
        library: Library,
        loader: IconLoader,
        target_name: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Use another icon for '{target_name}'")
        self.resize(720, 560)
        self._library = library
        self._loader = loader
        self._target = target_name
        self._names = library.icon_names()
        self.result_choice: tuple[str, str] | None = None

        self._build_ui()
        self._connect()
        self._seed_search()

    def _build_ui(self) -> None:
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Search for the icon name to borrow from…")
        self.search.setClearButtonEnabled(True)

        self.names = QListWidget(self)
        self.names.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.names.setIconSize(QSize(NAME_ICON_SIZE, NAME_ICON_SIZE))
        self.names.setUniformItemSizes(True)

        self.tiles = QListWidget(self)
        self.tiles.setViewMode(QListWidget.ViewMode.IconMode)
        self.tiles.setIconSize(QSize(TILE_SIZE, TILE_SIZE))
        self.tiles.setGridSize(QSize(TILE_SIZE + 62, TILE_SIZE + 52))
        self.tiles.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.tiles.setMovement(QListWidget.Movement.Static)
        self.tiles.setWordWrap(True)
        self.tiles.setUniformItemSizes(True)
        self.tiles.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)

        self.hint = QLabel(
            f"The artwork you pick is exported as <b>{self._target}</b>.", self
        )
        self.hint.setTextFormat(Qt.TextFormat.RichText)
        self.hint.setWordWrap(True)

        self.count = QLabel("", self)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Use this icon")
        self._set_ok_enabled(False)

        panes = QHBoxLayout()
        left = QVBoxLayout()
        left.addWidget(QLabel("Icon name", self))
        left.addWidget(self.names, 1)
        left.addWidget(self.count)
        right = QVBoxLayout()
        right.addWidget(QLabel("Available in", self))
        right.addWidget(self.tiles, 1)
        panes.addLayout(left, 3)
        panes.addLayout(right, 4)

        layout = QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addLayout(panes, 1)
        layout.addWidget(self.hint)
        layout.addWidget(self.buttons)

    def _connect(self) -> None:
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(SEARCH_DEBOUNCE_MS)
        self._debounce.timeout.connect(self._refilter)
        self.search.textChanged.connect(lambda _: self._debounce.start())

        self.names.currentItemChanged.connect(self._on_name_changed)
        self.tiles.currentItemChanged.connect(
            lambda current, _: self._set_ok_enabled(current is not None)
        )
        self.tiles.itemDoubleClicked.connect(lambda _: self._accept_choice())

        self.buttons.accepted.connect(self._accept_choice)
        self.buttons.rejected.connect(self.reject)

    def _set_ok_enabled(self, enabled: bool) -> None:
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(enabled)

    # -- searching ----------------------------------------------------------

    def _seed_search(self) -> None:
        """Open pre-searched for the target's own name.

        Separator-insensitive matching means ``switchuser`` already surfaces
        ``system-switch-user``, so the icon you are looking for is usually on
        screen before you type anything. If it finds nothing, fall back to the
        longest word so a compound name still gives some results.
        """
        self.search.setText(self._target)
        self._refilter()
        if self.names.count():
            return

        tokens = [t for t in self._target.replace("_", "-").split("-") if len(t) > 2]
        if tokens:
            self.search.setText(max(tokens, key=len))
            self._refilter()

    def _refilter(self) -> None:
        tokens = search.tokenize(self.search.text().strip())

        self.names.clear()
        self.tiles.clear()
        self._set_ok_enabled(False)

        if not tokens:
            self.count.setText("Type to search.")
            return

        matches = [
            name
            for name in self._names
            if name != self._target and search.matches(name, tokens)
        ]
        shown = matches[:MAX_RESULTS]

        for name in shown:
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, name)
            preview = self._first_preview(name, NAME_ICON_SIZE)
            if preview is not None:
                item.setIcon(preview)
            self.names.addItem(item)

        if len(matches) > len(shown):
            self.count.setText(f"{len(shown)} of {len(matches)} matches shown")
        else:
            self.count.setText(f"{len(matches)} match(es)")

        if shown:
            self.names.setCurrentRow(0)

    def _first_preview(self, name: str, size: int) -> QIcon | None:
        for index in self._library:
            entry = index.best_entry(name, size)
            if entry is None:
                continue
            pixmap = self._loader.blocking(entry.resolve(), size)
            if pixmap is not None:
                return QIcon(pixmap)
        return None

    # -- candidates ---------------------------------------------------------

    def _on_name_changed(self, current: QListWidgetItem | None, _previous) -> None:
        self.tiles.clear()
        self._set_ok_enabled(False)
        if current is None:
            return

        name = current.data(Qt.ItemDataRole.UserRole)
        for index, entry in self._library.candidates(name, TILE_SIZE):
            item = QListWidgetItem(index.theme.display_name)
            item.setData(Qt.ItemDataRole.UserRole, (index.theme_id, name))
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop
            )
            item.setToolTip(
                f"{index.theme.display_name}\n{entry.path}\n"
                f"{entry.context} · {entry.size}px"
            )
            pixmap = self._loader.blocking(entry.resolve(), TILE_SIZE)
            if pixmap is not None:
                item.setIcon(QIcon(pixmap))
            self.tiles.addItem(item)

        if self.tiles.count():
            self.tiles.setCurrentRow(0)

    def _accept_choice(self) -> None:
        item = self.tiles.currentItem()
        if item is None:
            return
        theme_id, source_name = item.data(Qt.ItemDataRole.UserRole)
        self.result_choice = (theme_id, source_name)
        self.chosen.emit(theme_id, source_name)
        self.accept()
