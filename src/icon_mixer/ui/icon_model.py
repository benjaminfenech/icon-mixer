"""The browser's model: one row per icon name, previewing the resulting mix.

Filtering is done in the model rather than through a ``QSortFilterProxyModel``
because the row count reaches ~27 000 across a full library, and a Python
``filterAcceptsRow`` called once per row per keystroke is the slowest possible
arrangement. Recomputing a visible-name list is one pass and stays instant.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from ..core import resolver, search
from ..core.library import Library
from ..core.project import MixProject, SelectionKind
from ..core.resolver import Origin, Resolution
from ..core.theme import IconEntry
from .icon_loader import IconLoader, cache_key

#: Extra roles the delegate reads.
ICON_NAME_ROLE = Qt.ItemDataRole.UserRole + 1
PICKED_ROLE = Qt.ItemDataRole.UserRole + 2
SOURCE_ROLE = Qt.ItemDataRole.UserRole + 3
MISSING_ROLE = Qt.ItemDataRole.UserRole + 4
RULE_ROLE = Qt.ItemDataRole.UserRole + 5


class PickFilter(str, Enum):
    ALL = "all"
    PICKED = "picked"
    UNPICKED = "unpicked"


class PreviewBackground(str, Enum):
    """Monochrome symbolic icons are invisible on the wrong background."""

    THEME = "theme"
    LIGHT = "light"
    DARK = "dark"
    CHECKER = "checker"


@dataclass(slots=True)
class BrowserFilter:
    text: str = ""
    context: str | None = None
    theme_id: str | None = None
    picks: PickFilter = PickFilter.ALL

    def matches_text(self, name: str) -> bool:
        if not self.text:
            return True
        return search.matches(name, search.tokenize(self.text))


class IconNameModel(QAbstractListModel):
    """Rows are icon names; the decoration is what the exported theme would show."""

    def __init__(
        self,
        library: Library,
        project: MixProject,
        loader: IconLoader,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._library = library
        self._project = project
        self._loader = loader
        self._preview_size = 48
        self._filter = BrowserFilter()
        self._all_names: list[str] = []
        self._visible: list[str] = []
        #: cache key -> row, so a finished render repaints exactly one row.
        self._awaiting: dict[str, int] = {}
        loader.rendered.connect(self._on_rendered)

    # -- data ---------------------------------------------------------------

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._visible)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self._visible):
            return None
        name = self._visible[index.row()]

        if role in (Qt.ItemDataRole.DisplayRole, ICON_NAME_ROLE):
            return name
        if role == PICKED_ROLE:
            return self._project.is_picked(name)
        if role == RULE_ROLE:
            return self.resolve(name).origin is Origin.RULE
        if role == SOURCE_ROLE:
            return self.source_label(name)
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(name)

        if role == MISSING_ROLE:
            return not self.in_theme(name)

        if role == Qt.ItemDataRole.DecorationRole:
            path = self.effective_path(name)
            if path is None:
                return self._loader.placeholder(self._preview_size)
            pixmap = self._loader.request(path, self._preview_size)
            if pixmap is None:
                self._awaiting[cache_key(path, self._preview_size)] = index.row()
                return self._loader.placeholder(self._preview_size)
            return pixmap
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    # -- resolution ---------------------------------------------------------

    def resolve(self, name: str) -> Resolution:
        """Where this icon comes from: explicit pick, category rule, or base."""
        return resolver.resolve(self._project, self._library, name)

    def effective_entry(self, name: str) -> IconEntry | None:
        """The entry the exported theme would use — pick, rule, then base."""
        selection = self.resolve(name).selection
        if selection is not None and selection.kind is SelectionKind.THEME:
            entry = self._library.lookup(
                selection.resolved_name(name),
                selection.source,
                self._preview_size,
                context=selection.context,
            )
            if entry is not None:
                return entry
        base = self._library.by_internal_name(self._project.base_theme_name)
        if base is None:
            return None
        return self._library.resolve_with_inheritance(
            name, base.theme_id, self._preview_size
        )

    def in_theme(self, name: str) -> bool:
        """Whether the exported theme would actually contain this icon.

        The browser lists the union of names across every loaded theme, so many
        rows are names the base theme has never heard of. They are still worth
        showing — that is how you discover an icon only one theme provides —
        but they are drawn faded to make the difference obvious.
        """
        if self.resolve(name).selection is not None:
            return True
        return self.effective_entry(name) is not None

    def preview_entry(self, name: str) -> IconEntry | None:
        """What to draw: the effective entry, else any theme that has the icon."""
        entry = self.effective_entry(name)
        if entry is not None:
            return entry
        for index in self._library:
            candidate = index.best_entry(name, self._preview_size)
            if candidate is not None:
                return candidate
        return None

    def effective_path(self, name: str) -> Path | None:
        selection = self.resolve(name).selection
        if selection is not None and selection.kind is SelectionKind.FILE:
            path = Path(selection.source)
            return path if path.is_file() else None
        entry = self.preview_entry(name)
        return entry.resolve() if entry is not None else None

    def source_label(self, name: str) -> str:
        resolution = self.resolve(name)
        selection = resolution.selection

        if selection is None:
            entry = self.effective_entry(name)
            if entry is None:
                return "not in your theme"
            index = self._library.get(entry.theme_id)
            label = index.theme.display_name if index else "base theme"
            return f"{label} (base)"

        if selection.kind is SelectionKind.FILE:
            return Path(selection.source).name

        index = self._library.get(selection.source)
        label = index.theme.display_name if index else "missing theme"
        if resolution.origin is Origin.RULE:
            return f"{label} ({resolution.rule_context} rule)"
        if selection.is_borrowed:
            return f"{label} · {selection.source_name}"
        return label

    def _tooltip(self, name: str) -> str:
        lines = [f"<b>{name}</b>", self.source_label(name)]
        contexts = self._library.contexts_for(name)
        if contexts:
            lines.append(", ".join(contexts))
        providers = self._library.providers(name)
        if providers:
            lines.append(f"{len(providers)} theme(s) provide this icon")
        return "<br>".join(lines)

    # -- filtering ----------------------------------------------------------

    def reload(self) -> None:
        """Rebuild the full name list from the library (after import/removal)."""
        self.beginResetModel()
        self._all_names = self._library.icon_names()
        self._visible = self._apply_filter()
        self._awaiting.clear()
        self.endResetModel()

    def set_filter(self, browser_filter: BrowserFilter) -> None:
        self.beginResetModel()
        self._filter = browser_filter
        self._visible = self._apply_filter()
        self._awaiting.clear()
        self.endResetModel()

    def _apply_filter(self) -> list[str]:
        f = self._filter
        names = self._all_names

        if f.theme_id:
            index = self._library.get(f.theme_id)
            names = index.names() if index else []

        in_context = self._library.names_in_context(f.context) if f.context else None

        # "Picked" means "differs from the base theme", which includes icons a
        # category rule supplies — otherwise a rule covering 300 Status icons
        # would leave them all showing as outstanding work.
        overridden = set(self._project.selections)
        if f.picks is not PickFilter.ALL:
            overridden |= resolver.rule_covered_names(self._project, self._library)

        result: list[str] = []
        for name in names:
            if not f.matches_text(name):
                continue
            if f.picks is PickFilter.PICKED and name not in overridden:
                continue
            if f.picks is PickFilter.UNPICKED and name in overridden:
                continue
            if in_context is not None and name not in in_context:
                continue
            result.append(name)
        return result

    @property
    def current_filter(self) -> BrowserFilter:
        return self._filter

    # -- presentation -------------------------------------------------------

    def preview_size(self) -> int:
        return self._preview_size

    def set_preview_size(self, size: int) -> None:
        if size == self._preview_size:
            return
        self._preview_size = size
        self._awaiting.clear()
        if self._visible:
            self.dataChanged.emit(
                self.index(0), self.index(len(self._visible) - 1),
                [Qt.ItemDataRole.DecorationRole],
            )

    def name_at(self, row: int) -> str | None:
        if 0 <= row < len(self._visible):
            return self._visible[row]
        return None

    def row_of(self, name: str) -> int:
        try:
            return self._visible.index(name)
        except ValueError:
            return -1

    def refresh_name(self, name: str) -> None:
        """Repaint one row after its selection changed."""
        row = self.row_of(name)
        if row >= 0:
            self.dataChanged.emit(self.index(row), self.index(row))

    def _on_rendered(self, key: str) -> None:
        row = self._awaiting.pop(key, None)
        if row is not None and row < len(self._visible):
            self.dataChanged.emit(
                self.index(row), self.index(row), [Qt.ItemDataRole.DecorationRole]
            )


def grid_cell_size(icon_size: int) -> QSize:
    """Cell geometry for the grid view.

    The floor keeps icon names readable at small preview sizes, where a cell
    sized purely by the artwork would elide almost every name.
    """
    return QSize(max(icon_size + 30, 104), icon_size + 40)


class IconItemDelegate(QStyledItemDelegate):
    """Paints an icon tile: preview background, artwork, name and pick marker."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._background = PreviewBackground.THEME
        self._icon_size = 48
        self._grid = True

    def set_background(self, background: PreviewBackground) -> None:
        self._background = background

    def set_icon_size(self, size: int) -> None:
        self._icon_size = size

    def set_grid_mode(self, grid: bool) -> None:
        self._grid = grid

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        if self._grid:
            return grid_cell_size(self._icon_size)
        return QSize(option.rect.width(), max(self._icon_size + 10, 26))

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex
    ) -> None:
        painter.save()
        style = option.widget.style() if option.widget else None
        if style is not None:
            style.drawPrimitive(
                QStyle.PrimitiveElement.PE_PanelItemViewItem, option, painter, option.widget
            )

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        text_colour = option.palette.color(
            QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text
        )

        pixmap = index.data(Qt.ItemDataRole.DecorationRole)
        rect = option.rect.adjusted(4, 4, -4, -4)

        if self._grid:
            icon_rect = rect.adjusted(0, 0, 0, -16)
            box = min(self._icon_size, icon_rect.width(), icon_rect.height())
            x = icon_rect.center().x() - box // 2
            y = icon_rect.top() + (icon_rect.height() - box) // 2
        else:
            box = min(self._icon_size, rect.height())
            x = rect.left()
            y = rect.center().y() - box // 2

        self._paint_background(painter, x, y, box)
        # Names the exported theme would not contain are drawn faded, so the
        # grid still doubles as a catalogue of what is available to pick.
        missing = bool(index.data(MISSING_ROLE))
        if missing:
            painter.setOpacity(0.4)
        if pixmap is not None and not pixmap.isNull():
            px = x + (box - pixmap.width()) // 2
            py = y + (box - pixmap.height()) // 2
            painter.drawPixmap(px, py, pixmap)

        painter.setPen(text_colour)
        if self._grid:
            label_rect = rect.adjusted(0, rect.height() - 16, 0, 0)
            elided = option.fontMetrics.elidedText(
                index.data(Qt.ItemDataRole.DisplayRole) or "",
                Qt.TextElideMode.ElideMiddle,
                label_rect.width(),
            )
            painter.drawText(
                label_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, elided
            )
        else:
            name_rect = rect.adjusted(box + 10, 0, 0, 0)
            name = index.data(Qt.ItemDataRole.DisplayRole) or ""
            source = index.data(SOURCE_ROLE) or ""
            painter.drawText(
                name_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name
            )
            painter.setPen(QColor(text_colour.red(), text_colour.green(), text_colour.blue(), 140))
            painter.drawText(
                name_rect,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                source,
            )

        painter.setOpacity(1.0)
        if index.data(PICKED_ROLE):
            self._paint_pick_marker(painter, option, x, y, box, dashed=False)
        elif index.data(RULE_ROLE):
            self._paint_pick_marker(painter, option, x, y, box, dashed=True)

        painter.restore()

    def _paint_background(self, painter: QPainter, x: int, y: int, box: int) -> None:
        if self._background is PreviewBackground.THEME:
            return
        if self._background is PreviewBackground.LIGHT:
            painter.fillRect(x, y, box, box, QColor(250, 250, 250))
        elif self._background is PreviewBackground.DARK:
            painter.fillRect(x, y, box, box, QColor(35, 38, 41))
        else:
            step = max(4, box // 6)
            light, dark = QColor(240, 240, 240), QColor(205, 205, 205)
            for row, cy in enumerate(range(y, y + box, step)):
                for col, cx in enumerate(range(x, x + box, step)):
                    width = min(step, x + box - cx)
                    height = min(step, y + box - cy)
                    painter.fillRect(
                        cx, cy, width, height, light if (row + col) % 2 == 0 else dark
                    )

    def _paint_pick_marker(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        x: int,
        y: int,
        box: int,
        *,
        dashed: bool,
    ) -> None:
        """Solid border for an explicit pick, dashed for one a rule supplies."""
        accent = option.palette.color(QPalette.ColorRole.Highlight)
        pen = QPen(accent, 2)
        if dashed:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(x - 2, y - 2, box + 4, box + 4)
