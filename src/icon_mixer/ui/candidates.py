"""The right dock: one tile per theme that provides the highlighted icon name."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core import resolver
from ..core.library import Library
from ..core.resolver import Origin
from ..core.project import MixProject, Selection, SelectionKind
from .icon_loader import IconLoader

TILE_SIZE = 64

#: ``data(Qt.UserRole)`` payload identifying what a tile means.
BASE_TILE = "\0base"
FILE_TILE = "\0file"
BORROWED_TILE = "\0borrowed"


class CandidatePanel(QWidget):
    """Shows every rendition of one icon name and lets the user choose one."""

    selection_made = Signal(str, object)  # icon name, Selection | None
    file_requested = Signal(str)  # icon name
    borrow_requested = Signal(str)  # icon name

    def __init__(
        self,
        library: Library,
        project: MixProject,
        loader: IconLoader,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._library = library
        self._project = project
        self._loader = loader
        self._name: str | None = None

        self._build_ui()
        self._connect()
        self.set_icon_name(None)

    def _build_ui(self) -> None:
        self.title = QLabel("No icon selected", self)
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)

        self.subtitle = QLabel("", self)
        self.subtitle.setWordWrap(True)

        self.context_box = QComboBox(self)
        self.context_box.setToolTip(
            "Some names exist in more than one context. Restrict the pick to one."
        )

        self.tiles = QListWidget(self)
        self.tiles.setViewMode(QListWidget.ViewMode.IconMode)
        self.tiles.setIconSize(QSize(TILE_SIZE, TILE_SIZE))
        self.tiles.setGridSize(QSize(TILE_SIZE + 62, TILE_SIZE + 52))
        self.tiles.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.tiles.setMovement(QListWidget.Movement.Static)
        self.tiles.setWordWrap(True)
        self.tiles.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tiles.setUniformItemSizes(True)

        self.clear_button = QPushButton("Clear pick", self)
        self.clear_button.setToolTip(
            "Remove the individual pick for this icon (Backspace). It then "
            "follows the category rule, or the base theme if there is none."
        )
        self.borrow_button = QPushButton("Another icon…", self)
        self.borrow_button.setToolTip(
            "Borrow the artwork of a differently named icon — themes disagree "
            "about naming, so the icon you want may exist under another name."
        )
        self.file_button = QPushButton("Use a file…", self)

        buttons = QHBoxLayout()
        buttons.addWidget(self.clear_button)
        buttons.addWidget(self.borrow_button)
        buttons.addWidget(self.file_button)

        context_row = QHBoxLayout()
        context_row.addWidget(QLabel("Context:", self))
        context_row.addWidget(self.context_box, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.addWidget(self.title)
        layout.addWidget(self.subtitle)
        layout.addLayout(context_row)
        layout.addWidget(self.tiles, 1)
        layout.addLayout(buttons)

    def _connect(self) -> None:
        self.context_box.currentIndexChanged.connect(self._on_context_changed)
        self.tiles.itemClicked.connect(self._on_tile_chosen)
        self.tiles.itemActivated.connect(self._on_tile_chosen)
        self.clear_button.clicked.connect(self._on_clear)
        self.borrow_button.clicked.connect(
            lambda: self._name and self.borrow_requested.emit(self._name)
        )
        self.file_button.clicked.connect(
            lambda: self._name and self.file_requested.emit(self._name)
        )
        QShortcut(QKeySequence(Qt.Key.Key_Backspace), self.tiles, self._on_clear)

    # -- population ---------------------------------------------------------

    def set_icon_name(self, name: str | None) -> None:
        self._name = name
        self.tiles.clear()

        enabled = name is not None
        self.clear_button.setEnabled(enabled)
        self.borrow_button.setEnabled(enabled)
        self.file_button.setEnabled(enabled)
        self.context_box.setEnabled(enabled)

        if name is None:
            self.title.setText("No icon selected")
            self.subtitle.setText("Choose an icon on the left to see it in every theme.")
            self.context_box.clear()
            return

        self.title.setText(name)
        self._populate_contexts(name)
        self._populate_tiles(name)

    def refresh(self) -> None:
        if self._name is not None:
            self.set_icon_name(self._name)

    def _populate_contexts(self, name: str) -> None:
        selection = self._project.selection_for(name)
        self.context_box.blockSignals(True)
        self.context_box.clear()
        self.context_box.addItem("Any", None)
        for context in self._library.contexts_for(name):
            self.context_box.addItem(context, context)
        if selection is not None and selection.context:
            position = self.context_box.findData(selection.context)
            if position >= 0:
                self.context_box.setCurrentIndex(position)
        self.context_box.blockSignals(False)

    def _current_context(self) -> str | None:
        return self.context_box.currentData()

    def _populate_tiles(self, name: str) -> None:
        selection = self._project.selection_for(name)
        context = self._current_context()

        # The first tile is always "no individual pick". What that lands on
        # depends on whether a category rule covers this icon, so the label has
        # to say which — otherwise clearing a pick looks like it did nothing.
        rule = resolver.resolve(self._project, self._library, name)
        rule_applies = rule.origin is Origin.RULE

        if rule_applies:
            default_entry = self._library.lookup(
                name, rule.selection.source, TILE_SIZE, context=rule.selection.context
            )
            owner = self._library.get(rule.selection.source)
            owner_label = owner.theme.display_name if owner else "?"
            default_text = f"{owner_label}\n({rule.rule_context} rule)"
            default_tip = (
                f"All {rule.rule_context} icons come from {owner_label}.\n"
                "Pick a theme below to override it for this icon alone."
            )
        else:
            base_index = self._library.by_internal_name(self._project.base_theme_name)
            default_entry = None
            if base_index is not None:
                default_entry = self._library.resolve_with_inheritance(
                    name, base_index.theme_id, TILE_SIZE, context=context
                )
            owner = (
                self._library.get(default_entry.theme_id) if default_entry else None
            )
            owner_label = owner.theme.display_name if owner else "base"
            default_text = f"Base · {owner_label}"
            default_tip = (
                f"What {self._project.base_theme_name or 'the base theme'} shows "
                f"for '{name}'."
            )

        if default_entry is not None:
            self._add_tile(
                text=default_text,
                path=default_entry.resolve(),
                payload=BASE_TILE,
                selected=selection is None,
                tooltip=f"{default_tip}\n{default_entry.path}",
            )

        # A borrowed pick is not among this name's own candidates, so it needs
        # its own tile — otherwise nothing on screen shows what is selected.
        if selection is not None and selection.is_borrowed:
            borrowed = self._library.lookup(
                selection.source_name,
                selection.source,
                TILE_SIZE,
                context=selection.context,
            )
            if borrowed is not None:
                owner = self._library.get(selection.source)
                owner_label = owner.theme.display_name if owner else "?"
                self._add_tile(
                    text=f"{owner_label}\n{selection.source_name}",
                    path=borrowed.resolve(),
                    payload=BORROWED_TILE,
                    selected=True,
                    tooltip=f"Borrowed from '{selection.source_name}' in "
                    f"{owner_label}\n{borrowed.path}",
                )

        candidates = self._library.candidates(name, TILE_SIZE, context=context)
        for index, entry in candidates:
            picked = (
                selection is not None
                and selection.kind is SelectionKind.THEME
                and not selection.is_borrowed
                and selection.source == index.theme_id
            )
            self._add_tile(
                text=index.theme.display_name,
                path=entry.resolve(),
                payload=index.theme_id,
                selected=picked,
                tooltip=f"{index.theme.display_name}\n{entry.path}\n"
                f"{entry.context} · {entry.size}px"
                + (f" @{entry.scale}x" if entry.scale != 1 else ""),
            )

        if selection is not None and selection.kind is SelectionKind.FILE:
            path = Path(selection.source)
            self._add_tile(
                text=path.name,
                path=path,
                payload=FILE_TILE,
                selected=True,
                tooltip=f"Custom file\n{path}",
            )

        count = self.tiles.count()
        if count == 0:
            self.subtitle.setText(
                "No loaded theme provides this icon. Import another theme or "
                "assign a file of your own."
            )
            return

        if selection is not None:
            picked_from = f"picked from {self._source_label(selection)}"
        elif rule_applies:
            picked_from = f"from the {rule.rule_context} rule ({owner_label})"
        else:
            picked_from = "using the base theme"
        self.subtitle.setText(f"{count} option(s) · {picked_from}")

    def _source_label(self, selection: Selection) -> str:
        if selection.kind is SelectionKind.FILE:
            return Path(selection.source).name
        index = self._library.get(selection.source)
        label = index.theme.display_name if index else "a theme that is no longer loaded"
        if selection.is_borrowed:
            return f"{label} (as '{selection.source_name}')"
        return label

    def _add_tile(
        self, *, text: str, path: Path, payload: str, selected: bool, tooltip: str
    ) -> None:
        item = QListWidgetItem(text)
        item.setData(Qt.ItemDataRole.UserRole, payload)
        item.setToolTip(tooltip)
        item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)

        # Only a handful of tiles are ever shown, so rendering them inline is
        # cheaper than the round trip through the thread pool.
        pixmap = self._loader.blocking(path, TILE_SIZE)
        if pixmap is not None:
            item.setIcon(QIcon(pixmap))

        self.tiles.addItem(item)
        if selected:
            item.setSelected(True)
            self.tiles.setCurrentItem(item)

    # -- interaction --------------------------------------------------------

    def _on_context_changed(self) -> None:
        if self._name is not None:
            self.tiles.clear()
            self._populate_tiles(self._name)

    def _on_tile_chosen(self, item: QListWidgetItem) -> None:
        if self._name is None:
            return
        payload = item.data(Qt.ItemDataRole.UserRole)
        if payload == BASE_TILE:
            self.selection_made.emit(self._name, None)
        elif payload in (FILE_TILE, BORROWED_TILE):
            return  # already the active pick
        else:
            self.selection_made.emit(
                self._name, Selection.from_theme(payload, self._current_context())
            )

    def _on_clear(self) -> None:
        if self._name is not None:
            self.selection_made.emit(self._name, None)
