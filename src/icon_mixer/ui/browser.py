"""The centre pane: search, grid/list toggle and the icon list itself."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..core.library import Library
from ..core.project import MixProject
from .icon_loader import IconLoader
from .icon_model import (
    BrowserFilter,
    IconItemDelegate,
    IconNameModel,
    PickFilter,
    PreviewBackground,
    grid_cell_size,
)
from .qtutil import combo_enum

#: Typing filters 27 000 rows; a short debounce keeps every keystroke smooth.
SEARCH_DEBOUNCE_MS = 150

PREVIEW_SIZES = [16, 22, 24, 32, 48, 64, 96, 128]


class IconBrowser(QWidget):
    """Search + view of all icon names, previewing the current mix."""

    current_name_changed = Signal(str)
    activated = Signal(str)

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
        self._filter = BrowserFilter()

        self.model = IconNameModel(library, project, loader, self)
        self.delegate = IconItemDelegate(self)

        self._build_ui()
        self._connect()
        self.model.reload()
        self._apply_view_mode(grid=True)

    # -- construction -------------------------------------------------------

    def _build_ui(self) -> None:
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("Search icon names…   (Ctrl+F)")
        self.search.setClearButtonEnabled(True)

        self.picks_filter = QComboBox(self)
        self.picks_filter.addItem("All icons", PickFilter.ALL)
        self.picks_filter.addItem("Picked only", PickFilter.PICKED)
        self.picks_filter.addItem("Not picked", PickFilter.UNPICKED)

        self.grid_button = QToolButton(self)
        self.grid_button.setText("Grid")
        self.grid_button.setCheckable(True)
        self.grid_button.setChecked(True)

        self.list_button = QToolButton(self)
        self.list_button.setText("List")
        self.list_button.setCheckable(True)

        self.background = QComboBox(self)
        self.background.addItem("Theme background", PreviewBackground.THEME)
        self.background.addItem("Light", PreviewBackground.LIGHT)
        self.background.addItem("Dark", PreviewBackground.DARK)
        self.background.addItem("Checkerboard", PreviewBackground.CHECKER)

        self.size_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.size_slider.setRange(0, len(PREVIEW_SIZES) - 1)
        self.size_slider.setValue(PREVIEW_SIZES.index(48))
        self.size_slider.setFixedWidth(110)
        self.size_slider.setToolTip("Preview size")

        self.size_label = QLabel("48 px", self)
        self.count_label = QLabel("", self)
        self.count_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self.view = QListView(self)
        self.view.setModel(self.model)
        self.view.setItemDelegate(self.delegate)
        self.view.setUniformItemSizes(True)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.picks_filter)
        top.addWidget(self.grid_button)
        top.addWidget(self.list_button)

        bottom = QHBoxLayout()
        bottom.addWidget(QLabel("Preview:", self))
        bottom.addWidget(self.background)
        bottom.addWidget(self.size_slider)
        bottom.addWidget(self.size_label)
        bottom.addStretch(1)
        bottom.addWidget(self.count_label)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addLayout(top)
        layout.addWidget(self.view, 1)
        layout.addLayout(bottom)

    def _connect(self) -> None:
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(SEARCH_DEBOUNCE_MS)
        self._debounce.timeout.connect(self._refilter)
        self.search.textChanged.connect(lambda _: self._debounce.start())

        self.picks_filter.currentIndexChanged.connect(self._refilter)
        self.background.currentIndexChanged.connect(self._on_background_changed)
        self.size_slider.valueChanged.connect(self._on_size_changed)

        self.grid_button.clicked.connect(lambda: self._apply_view_mode(grid=True))
        self.list_button.clicked.connect(lambda: self._apply_view_mode(grid=False))

        self.view.selectionModel().currentChanged.connect(self._on_current_changed)
        self.view.doubleClicked.connect(
            lambda index: self.activated.emit(index.data(Qt.ItemDataRole.DisplayRole))
        )
        self.model.modelReset.connect(self._update_count)

        QShortcut(QKeySequence.StandardKey.Find, self, self.focus_search)

    # -- view modes ---------------------------------------------------------

    def _apply_view_mode(self, *, grid: bool) -> None:
        self.grid_button.setChecked(grid)
        self.list_button.setChecked(not grid)
        self.delegate.set_grid_mode(grid)

        current = self.current_name()
        if grid:
            size = self.preview_size()
            self.view.setViewMode(QListView.ViewMode.IconMode)
            self.view.setFlow(QListView.Flow.LeftToRight)
            self.view.setWrapping(True)
            self.view.setResizeMode(QListView.ResizeMode.Adjust)
            self.view.setGridSize(grid_cell_size(size))
            self.view.setSpacing(2)
        else:
            self.view.setViewMode(QListView.ViewMode.ListMode)
            self.view.setFlow(QListView.Flow.TopToBottom)
            self.view.setWrapping(False)
            self.view.setResizeMode(QListView.ResizeMode.Adjust)
            self.view.setGridSize(QSize())
            self.view.setSpacing(0)

        self.view.scheduleDelayedItemsLayout()
        if current:
            self.select_name(current)

    # -- filtering ----------------------------------------------------------

    def _refilter(self) -> None:
        current = self.current_name()
        self._filter.text = self.search.text().strip()
        self._filter.picks = combo_enum(self.picks_filter, PickFilter, PickFilter.ALL)
        self.model.set_filter(self._filter)
        self._update_count()
        if current:
            self.select_name(current)

    def set_context(self, context: str | None) -> None:
        self._filter.context = context
        self._refilter()

    def set_theme_filter(self, theme_id: str | None) -> None:
        self._filter.theme_id = theme_id
        self._refilter()

    def reload(self) -> None:
        """Rebuild after the library changed (import, removal, reorder)."""
        current = self.current_name()
        self.model.reload()
        self.model.set_filter(self._filter)
        self._update_count()
        if current:
            self.select_name(current)

    def refresh_name(self, name: str) -> None:
        self.model.refresh_name(name)
        self._update_count()

    def refresh_all(self) -> None:
        self.view.viewport().update()

    # -- preview ------------------------------------------------------------

    def preview_size(self) -> int:
        return PREVIEW_SIZES[self.size_slider.value()]

    def _on_size_changed(self) -> None:
        size = self.preview_size()
        self.size_label.setText(f"{size} px")
        self.model.set_preview_size(size)
        self.delegate.set_icon_size(size)
        if self.view.viewMode() == QListView.ViewMode.IconMode:
            self.view.setGridSize(grid_cell_size(size))
        self.view.scheduleDelayedItemsLayout()

    def _on_background_changed(self) -> None:
        self.delegate.set_background(
            combo_enum(self.background, PreviewBackground, PreviewBackground.THEME)
        )
        self.view.viewport().update()

    # -- selection ----------------------------------------------------------

    def current_name(self) -> str | None:
        index = self.view.currentIndex()
        if not index.isValid():
            return None
        return index.data(Qt.ItemDataRole.DisplayRole)

    def select_name(self, name: str) -> bool:
        row = self.model.row_of(name)
        if row < 0:
            return False
        index = self.model.index(row)
        self.view.setCurrentIndex(index)
        self.view.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)
        return True

    def focus_search(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def _on_current_changed(self, current, _previous) -> None:
        if current.isValid():
            self.current_name_changed.emit(current.data(Qt.ItemDataRole.DisplayRole))

    def _update_count(self) -> None:
        shown = self.model.rowCount()
        total = len(self._library.icon_names())
        picked = self._project.selection_count()
        if shown == total:
            self.count_label.setText(f"{total:,} icons · {picked:,} picked")
        else:
            self.count_label.setText(f"{shown:,} of {total:,} icons · {picked:,} picked")
