"""The main window: docks, toolbar, and the wiring between them."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDockWidget,
    QFileDialog,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__
from ..core import apply as apply_module
from ..core import discovery, exporter, importer, paths, resolver
from ..core.importer import ImportError_
from ..core.index_parser import load_theme
from ..core.library import Library
from ..core.project import MixProject, Selection
from ..core.theme import ICON_EXTENSIONS
from .borrow_dialog import BorrowIconDialog
from .browser import IconBrowser
from .category_rules import CategoryRulesDialog
from .candidates import CandidatePanel
from .export_dialog import ExportDialog, run_apply
from .icon_loader import IconLoader
from .theme_manager import ThemeManagerDialog

ALL_CONTEXTS = "\0all"
ALL_THEMES = "\0all"

#: Themes loaded on first run, so the app is useful before any configuration.
DEFAULT_THEME_LIMIT = 6

IMAGE_FILTER = "Icon files (" + " ".join(f"*{ext}" for ext in ICON_EXTENSIONS) + ")"


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Icon Mixer")
        self.resize(1280, 820)

        self.settings = QSettings("icon-mixer", "icon-mixer")
        self.library = Library()
        self.project = MixProject()
        self.loader = IconLoader(self)

        self._load_initial_themes()

        self.browser = IconBrowser(self.library, self.project, self.loader, self)
        self.candidates = CandidatePanel(self.library, self.project, self.loader, self)

        self.setCentralWidget(self.browser)
        self._build_left_dock()
        self._build_right_dock()
        self._build_actions()
        self._connect()

        self._restore_geometry()
        self._update_title()
        self.statusBar().showMessage(
            f"{len(self.library)} theme(s) loaded · "
            f"{len(self.library.icon_names()):,} icon names"
        )

    # -- startup ------------------------------------------------------------

    def _load_initial_themes(self) -> None:
        """Load whatever the user had last time, else a sensible default set."""
        remembered = self.settings.value("library/themes", [], type=list) or []
        for root in remembered:
            theme = load_theme(Path(root))
            if theme is not None:
                self.library.add(theme)

        if not len(self.library):
            installed = [t for t in discovery.discover_themes() if not t.hidden]
            active = apply_module.current_theme()
            preferred = [t for t in installed if t.internal_name == active]
            others = [t for t in installed if t.internal_name != active]
            for theme in (preferred + others)[:DEFAULT_THEME_LIMIT]:
                self.library.add(theme)

        self.project.sources = self.library.theme_ids()
        if not self.project.base_theme_name and len(self.library):
            active = apply_module.current_theme()
            match = self.library.by_internal_name(active) if active else None
            self.project.base_theme_name = (
                match.theme.internal_name
                if match
                else self.library.indexes[0].theme.internal_name
            )

    # -- docks --------------------------------------------------------------

    def _build_left_dock(self) -> None:
        panel = QWidget(self)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)

        layout.addWidget(QLabel("Base theme", panel))
        self.base_combo = QComboBox(panel)
        layout.addWidget(self.base_combo)

        layout.addWidget(QLabel("Show icons from", panel))
        self.theme_combo = QComboBox(panel)
        layout.addWidget(self.theme_combo)

        layout.addWidget(QLabel("Category", panel))
        self.context_list = QListWidget(panel)
        self.context_list.setToolTip(
            "Right-click a category to take all of its icons from one theme."
        )
        self.context_list.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        layout.addWidget(self.context_list, 1)

        self._refresh_theme_combos()
        self._refresh_contexts()

        dock = QDockWidget("Library", self)
        dock.setObjectName("library-dock")
        dock.setWidget(panel)
        dock.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
        self.left_dock = dock

    def _build_right_dock(self) -> None:
        dock = QDockWidget("Choose an icon", self)
        dock.setObjectName("candidates-dock")
        dock.setWidget(self.candidates)
        dock.setAllowedAreas(
            Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.LeftDockWidgetArea
        )
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        self.right_dock = dock
        self.resizeDocks([dock], [360], Qt.Orientation.Horizontal)

    def _build_actions(self) -> None:
        toolbar = self.addToolBar("Main")
        toolbar.setObjectName("main-toolbar")
        toolbar.setMovable(False)

        def add(text: str, slot, shortcut: QKeySequence | str | None = None, tip: str = ""):
            action = QAction(text, self)
            action.triggered.connect(slot)
            if shortcut:
                action.setShortcut(shortcut)
            if tip:
                action.setToolTip(tip)
            toolbar.addAction(action)
            return action

        add("New", self.new_project, QKeySequence.StandardKey.New)
        add("Open…", self.open_project, QKeySequence.StandardKey.Open)
        add("Save", self.save_project, QKeySequence.StandardKey.Save)
        add("Save as…", self.save_project_as, QKeySequence.StandardKey.SaveAs)
        toolbar.addSeparator()
        add("Themes…", self.manage_themes, "Ctrl+T", "Import and prioritise source themes")
        add(
            "Categories…",
            self.edit_category_rules,
            "Ctrl+K",
            "Take a whole category of icons from one theme",
        )
        toolbar.addSeparator()
        add("Export…", self.export_theme, "Ctrl+E", "Write the mix out as an icon theme")
        self.apply_action = add(
            "Apply", self.apply_theme, "Ctrl+Shift+A", "Activate the exported theme"
        )
        toolbar.addSeparator()
        add("About", self.show_about)

    def _connect(self) -> None:
        self.browser.current_name_changed.connect(self.candidates.set_icon_name)
        # Double-clicking an icon jumps straight to choosing its source.
        self.browser.activated.connect(lambda _: self.candidates.tiles.setFocus())
        self.candidates.selection_made.connect(self._on_selection_made)
        self.candidates.file_requested.connect(self._on_file_requested)
        self.candidates.borrow_requested.connect(self._on_borrow_requested)

        self.base_combo.currentIndexChanged.connect(self._on_base_changed)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_filter_changed)
        self.context_list.currentItemChanged.connect(self._on_context_changed)
        self.context_list.customContextMenuRequested.connect(self._on_category_menu)

    # -- left dock contents -------------------------------------------------

    def _refresh_theme_combos(self) -> None:
        for combo in (self.base_combo, self.theme_combo):
            combo.blockSignals(True)
        self.base_combo.clear()
        self.theme_combo.clear()
        self.theme_combo.addItem("All themes", ALL_THEMES)

        for index in self.library:
            self.base_combo.addItem(index.theme.display_name, index.theme.internal_name)
            self.theme_combo.addItem(index.theme.display_name, index.theme_id)

        position = self.base_combo.findData(self.project.base_theme_name)
        if position >= 0:
            self.base_combo.setCurrentIndex(position)
        elif self.base_combo.count():
            self.base_combo.setCurrentIndex(0)
            self.project.base_theme_name = self.base_combo.currentData()

        for combo in (self.base_combo, self.theme_combo):
            combo.blockSignals(False)

    def _refresh_contexts(self) -> None:
        previous = None
        current_item = self.context_list.currentItem()
        if current_item is not None:
            previous = current_item.data(Qt.ItemDataRole.UserRole)

        self.context_list.blockSignals(True)
        self.context_list.clear()
        everything = QListWidgetItem("All categories")
        everything.setData(Qt.ItemDataRole.UserRole, ALL_CONTEXTS)
        self.context_list.addItem(everything)

        for context in self.library.contexts():
            rule = self.project.context_rule(context)
            index = self.library.get(rule) if rule else None
            # Showing the rule inline is the only place a user can see, at a
            # glance, that a whole category has been redirected.
            label = f"{context}  →  {index.theme.display_name}" if index else context
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, context)
            if index is not None:
                item.setToolTip(
                    f"All {context} icons come from {index.theme.display_name}.\n"
                    "Right-click to change."
                )
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.context_list.addItem(item)

        row = 0
        if previous is not None:
            for i in range(self.context_list.count()):
                if self.context_list.item(i).data(Qt.ItemDataRole.UserRole) == previous:
                    row = i
                    break
        self.context_list.setCurrentRow(row)
        self.context_list.blockSignals(False)

    def _on_base_changed(self) -> None:
        self.project.base_theme_name = self.base_combo.currentData() or ""
        self.project.dirty = True
        self.loader.clear()
        self.browser.refresh_all()
        self.candidates.refresh()
        self._update_title()

    def _on_theme_filter_changed(self) -> None:
        data = self.theme_combo.currentData()
        self.browser.set_theme_filter(None if data == ALL_THEMES else data)

    def _on_context_changed(self, current: QListWidgetItem | None) -> None:
        if current is None:
            return
        data = current.data(Qt.ItemDataRole.UserRole)
        self.browser.set_context(None if data == ALL_CONTEXTS else data)

    # -- selection ----------------------------------------------------------

    def _on_selection_made(self, name: str, selection: Selection | None) -> None:
        if selection is None:
            self.project.clear_selection(name)
        else:
            self.project.select(name, selection)
        self.browser.refresh_name(name)
        self.candidates.refresh()
        self._update_title()
        self.statusBar().showMessage(
            f"{self.project.selection_count():,} icon(s) picked", 4000
        )

    def _on_borrow_requested(self, name: str) -> None:
        dialog = BorrowIconDialog(self.library, self.loader, name, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_choice:
            return
        theme_id, source_name = dialog.result_choice
        self._on_selection_made(
            name, Selection.from_theme(theme_id, source_name=source_name)
        )

    def _on_file_requested(self, name: str) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, f"Choose an image for '{name}'", str(Path.home()), IMAGE_FILTER
        )
        if not path:
            return

        contexts = self.library.contexts_for(name) or ["Applications"]
        context = contexts[0]
        if len(contexts) > 1:
            chosen, ok = QInputDialog.getItem(
                self, "Category", f"Which category does '{name}' belong to?", contexts, 0, False
            )
            if not ok:
                return
            context = chosen

        try:
            stored = importer.add_loose_icon(Path(path), name, context)
        except ImportError_ as exc:
            QMessageBox.warning(self, "Could not use that file", str(exc))
            return

        # The custom theme is a real theme, so make sure it is in the library.
        custom = importer.custom_theme()
        if custom is not None and custom.theme_id not in self.library:
            self.library.add(custom, use_cache=False)
            self._refresh_theme_combos()
            self.browser.reload()

        self._on_selection_made(name, Selection.from_file(stored, context))

    # -- project actions ----------------------------------------------------

    def _confirm_discard(self) -> bool:
        if not self.project.dirty:
            return True
        answer = QMessageBox.question(
            self,
            "Unsaved changes",
            "This mix has unsaved changes. Discard them?",
            QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Cancel:
            return False
        if answer == QMessageBox.StandardButton.Save:
            return self.save_project()
        return True

    def new_project(self) -> None:
        if not self._confirm_discard():
            return
        # Reset in place: the browser, model and candidate panel all hold a
        # reference to this exact project instance.
        fresh = MixProject(base_theme_name=self.project.base_theme_name)
        self._adopt(fresh)
        self.project.sources = self.library.theme_ids()
        self.browser.reload()
        self.candidates.refresh()
        self._update_title()

    _PROJECT_FIELDS = (
        "display_name",
        "comment",
        "base_theme_name",
        "theme_dir_name",
        "export_mode",
        "sources",
        "selections",
        "context_rules",
        "file_path",
    )

    def _adopt(self, other: MixProject) -> None:
        for field_name in self._PROJECT_FIELDS:
            setattr(self.project, field_name, getattr(other, field_name))
        self.project.dirty = False

    def open_project(self) -> None:
        if not self._confirm_discard():
            return
        paths.ensure_dir(paths.projects_dir())
        path, _ = QFileDialog.getOpenFileName(
            self, "Open mix", str(paths.projects_dir()), "Icon Mixer projects (*.json)"
        )
        if not path:
            return
        try:
            loaded = MixProject.load(Path(path))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Could not open project", str(exc))
            return

        # Copy into the existing instance so the widgets keep their reference.
        self._adopt(loaded)

        missing = self._load_project_sources()
        self._refresh_theme_combos()
        self._refresh_contexts()
        self.browser.reload()
        self.candidates.refresh()
        self._update_title()

        if missing:
            QMessageBox.information(
                self,
                "Some themes are missing",
                "These source themes could not be found, so icons picked from "
                "them will fall back to the base theme:\n\n" + "\n".join(missing),
            )

    def _load_project_sources(self) -> list[str]:
        missing: list[str] = []
        for root in self.project.sources:
            if root in self.library:
                continue
            theme = load_theme(Path(root))
            if theme is None:
                missing.append(root)
            else:
                self.library.add(theme)
        if self.project.sources:
            self.library.reorder([s for s in self.project.sources if s in self.library])
        return missing

    def save_project(self) -> bool:
        if self.project.file_path is None:
            return self.save_project_as()
        try:
            self.project.save()
        except OSError as exc:
            QMessageBox.warning(self, "Could not save", str(exc))
            return False
        self._update_title()
        self.statusBar().showMessage(f"Saved to {self.project.file_path}", 5000)
        return True

    def save_project_as(self) -> bool:
        paths.ensure_dir(paths.projects_dir())
        suggestion = paths.projects_dir() / f"{self.project.output_name}.json"
        path, _ = QFileDialog.getSaveFileName(
            self, "Save mix", str(suggestion), "Icon Mixer projects (*.json)"
        )
        if not path:
            return False
        try:
            self.project.save(Path(path))
        except OSError as exc:
            QMessageBox.warning(self, "Could not save", str(exc))
            return False
        self._update_title()
        self.statusBar().showMessage(f"Saved to {self.project.file_path}", 5000)
        return True

    # -- theme actions ------------------------------------------------------

    def edit_category_rules(self) -> None:
        if not len(self.library):
            QMessageBox.information(
                self, "No themes loaded", "Import at least one theme first."
            )
            return
        dialog = CategoryRulesDialog(self.project, self.library, self)
        dialog.exec()
        if dialog.changed:
            self._after_rules_changed()

    def _on_category_menu(self, position) -> None:
        """Right-click a category to point it at a theme in one step."""
        item = self.context_list.itemAt(position)
        if item is None:
            return
        context = item.data(Qt.ItemDataRole.UserRole)
        if context == ALL_CONTEXTS:
            return

        menu = QMenu(self)
        menu.addSection(f"All {context} icons from…")
        current = self.project.context_rule(context)

        base_action = menu.addAction("Base theme")
        base_action.setCheckable(True)
        base_action.setChecked(current is None)
        base_action.setData(None)

        for index in self.library:
            covered = len(index.names_in_context(context))
            if not covered:
                continue
            action = menu.addAction(f"{index.theme.display_name}  ({covered:,})")
            action.setCheckable(True)
            action.setChecked(current == index.theme_id)
            action.setData(index.theme_id)

        menu.addSeparator()
        manage = menu.addAction("All categories…")

        chosen = menu.exec(self.context_list.mapToGlobal(position))
        if chosen is None:
            return
        if chosen is manage:
            self.edit_category_rules()
            return

        theme_id = chosen.data()
        if theme_id:
            self.project.set_context_rule(context, theme_id)
        else:
            self.project.clear_context_rule(context)
        self._after_rules_changed()

    def _after_rules_changed(self) -> None:
        self.loader.clear()
        self._refresh_contexts()
        self.browser.reload()
        self.candidates.refresh()
        self._update_title()
        covered = resolver.rule_covered_names(self.project, self.library)
        self.statusBar().showMessage(
            f"{self.project.rule_count()} category rule(s) covering "
            f"{len(covered):,} icon(s)",
            8000,
        )

    def manage_themes(self) -> None:
        dialog = ThemeManagerDialog(self.library, self)
        dialog.exec()
        if not dialog.changed:
            return

        orphaned = 0
        for theme_id in dialog.removed_theme_ids:
            orphaned += self.project.drop_source(theme_id)
        self.project.sources = self.library.theme_ids()

        self._refresh_theme_combos()
        self._refresh_contexts()
        self.browser.reload()
        self.candidates.refresh()
        self._update_title()

        message = (
            f"{len(self.library)} theme(s) loaded · "
            f"{len(self.library.icon_names()):,} icon names"
        )
        if orphaned:
            message += f" · {orphaned:,} pick(s) dropped with removed themes"
        self.statusBar().showMessage(message, 8000)

    def export_theme(self) -> None:
        if not len(self.library):
            QMessageBox.information(
                self, "Nothing to export", "Import at least one theme first."
            )
            return
        dialog = ExportDialog(self.project, self.library, self)
        dialog.exec()
        self._update_title()

    def apply_theme(self) -> None:
        target = self.project.default_output_dir()
        if not exporter.is_generated_theme(target):
            QMessageBox.information(
                self,
                "Export it first",
                f"No theme generated by Icon Mixer was found at {target}.\n\n"
                "Export the mix, then apply it.",
            )
            return
        run_apply(self.project.output_name, self)

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "About Icon Mixer",
            f"<b>Icon Mixer {__version__}</b>"
            "<p>Pick your favourite icons from several themes and build a "
            "freedesktop icon theme out of them.</p>"
            f"<p>Desktop detected: {apply_module.detect_desktop().value}<br>"
            f"Themes are written to <code>{paths.user_icons_dir()}</code></p>",
        )

    # -- window state -------------------------------------------------------

    def _update_title(self) -> None:
        marker = "*" if self.project.dirty else ""
        picks = self.project.selection_count()
        self.setWindowTitle(
            f"{marker}{self.project.display_name} — {picks:,} picked — Icon Mixer"
        )

    def _restore_geometry(self) -> None:
        geometry = self.settings.value("window/geometry")
        if geometry:
            self.restoreGeometry(geometry)
        state = self.settings.value("window/state")
        if state:
            self.restoreState(state)

    def closeEvent(self, event) -> None:
        if not self._confirm_discard():
            event.ignore()
            return
        self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.setValue("window/state", self.saveState())
        self.settings.setValue("library/themes", self.library.theme_ids())
        self.loader.shutdown()
        super().closeEvent(event)


def main() -> int:
    import sys

    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName("Icon Mixer")
    app.setOrganizationName("icon-mixer")
    app.setDesktopFileName("icon-mixer")

    window = MainWindow()
    window.show()
    return app.exec()
