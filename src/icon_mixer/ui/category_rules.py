"""Assign a whole category to one theme — "all Status icons from Breeze".

Stored as a rule rather than as thousands of individual picks: the project
stays small, the rule keeps up when the source theme is updated, and any icon
you picked by hand still wins over it.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core import resolver
from ..core.library import Library
from ..core.project import MixProject

NO_RULE = ""

COLUMN_CATEGORY = 0
COLUMN_THEME = 1
COLUMN_COUNT = 2


class CategoryRulesDialog(QDialog):
    """One row per category, each with the theme it should come from."""

    def __init__(
        self, project: MixProject, library: Library, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Category rules")
        self.resize(660, 520)
        self._project = project
        self._library = library
        self.changed = False

        self._contexts = library.contexts()
        self._build_ui()
        self._populate()

    def _build_ui(self) -> None:
        base = self._project.base_theme_name or "the base theme"
        self.intro = QLabel(
            f"Choose where each category of icons comes from. Anything left on "
            f"<b>Base theme</b> follows <b>{base}</b>. Icons you picked "
            f"individually always win over a category rule.",
            self,
        )
        self.intro.setTextFormat(Qt.TextFormat.RichText)
        self.intro.setWordWrap(True)

        self.table = QTableWidget(len(self._contexts), 3, self)
        self.table.setHorizontalHeaderLabels(["Category", "Take icons from", "Icons"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COLUMN_CATEGORY, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COLUMN_THEME, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COLUMN_COUNT, QHeaderView.ResizeMode.ResizeToContents)

        self.summary = QLabel(self)
        self.summary.setWordWrap(True)

        self.clear_button = QPushButton("Clear all rules", self)
        self.clear_button.clicked.connect(self._clear_all)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=self)
        buttons.addButton(self.clear_button, QDialogButtonBox.ButtonRole.ResetRole)
        buttons.rejected.connect(self.accept)
        buttons.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.accept)

        layout = QVBoxLayout(self)
        layout.addWidget(self.intro)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.summary)
        layout.addWidget(buttons)

    # -- population ---------------------------------------------------------

    def _populate(self) -> None:
        self._combos: dict[str, QComboBox] = {}

        for row, context in enumerate(self._contexts):
            label = QTableWidgetItem(context)
            label.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(row, COLUMN_CATEGORY, label)

            combo = QComboBox(self)
            combo.addItem("Base theme", NO_RULE)
            for index in self._library:
                # Only offer themes that actually have icons in this category.
                covered = len(index.names_in_context(context))
                if covered:
                    combo.addItem(
                        f"{index.theme.display_name}  ({covered:,})", index.theme_id
                    )

            current = self._project.context_rule(context)
            position = combo.findData(current) if current else 0
            combo.setCurrentIndex(position if position >= 0 else 0)
            combo.currentIndexChanged.connect(
                lambda _, c=context: self._on_rule_changed(c)
            )

            self.table.setCellWidget(row, COLUMN_THEME, combo)
            self._combos[context] = combo

            count = QTableWidgetItem()
            count.setTextAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            count.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(row, COLUMN_COUNT, count)

        self._refresh_counts()

    def _refresh_counts(self) -> None:
        for row, context in enumerate(self._contexts):
            theme_id = self._project.context_rule(context)
            item = self.table.item(row, COLUMN_COUNT)
            if theme_id:
                item.setText(f"{resolver.rule_size(self._library, context, theme_id):,}")
            else:
                item.setText("—")
        self._refresh_summary()

    def _refresh_summary(self) -> None:
        rules = self._project.rule_count()
        if not rules:
            self.summary.setText("No category rules — every icon follows the base theme.")
            return
        covered = len(resolver.rule_covered_names(self._project, self._library))
        self.summary.setText(
            f"{rules} rule(s) covering {covered:,} icon(s), on top of "
            f"{self._project.selection_count():,} individual pick(s)."
        )

    # -- actions ------------------------------------------------------------

    def _on_rule_changed(self, context: str) -> None:
        theme_id = self._combos[context].currentData()
        if theme_id:
            self._project.set_context_rule(context, theme_id)
        else:
            self._project.clear_context_rule(context)
        self.changed = True
        self._refresh_counts()

    def _clear_all(self) -> None:
        if not self._project.rule_count():
            return
        for context, combo in self._combos.items():
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
            self._project.clear_context_rule(context)
        self.changed = True
        self._refresh_counts()
