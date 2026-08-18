"""Export settings, threaded export with cancel, and the Apply step."""

from __future__ import annotations

from pathlib import Path

from dataclasses import dataclass

from PySide6.QtCore import QEventLoop, QObject, QThread, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressDialog,
    QVBoxLayout,
    QWidget,
)

from ..core import apply as apply_module
from ..core import exporter
from ..core.exporter import ExportCancelled, ExportError, ExportResult
from ..core.library import Library
from ..core.project import ExportMode, MixProject
from .qtutil import combo_enum


@dataclass(slots=True)
class _Outcome:
    """How an export run ended: ``ok``, ``failed`` or ``cancelled``."""

    kind: str = "cancelled"
    result: ExportResult | None = None
    message: str = ""


class _ExportWorker(QObject):
    """Runs :func:`exporter.export` off the GUI thread."""

    progress = Signal(int, int, str)
    finished = Signal(object)  # ExportResult
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, project: MixProject, library: Library, output_dir: Path) -> None:
        super().__init__()
        self._project = project
        self._library = library
        self._output_dir = output_dir
        self._stop = False

    def cancel(self) -> None:
        self._stop = True

    def run(self) -> None:
        def report(done: int, total: int, message: str) -> bool:
            self.progress.emit(done, total, message)
            return not self._stop

        try:
            result = exporter.export(
                self._project, self._library, self._output_dir, progress=report
            )
        except ExportCancelled:
            self.cancelled.emit()
        except ExportError as exc:
            self.failed.emit(str(exc))
        except OSError as exc:  # pragma: no cover - filesystem failure
            self.failed.emit(f"Export failed: {exc}")
        else:
            self.finished.emit(result)


class ExportDialog(QDialog):
    """Collects export settings, then runs the export with a progress dialog."""

    def __init__(
        self,
        project: MixProject,
        library: Library,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export icon theme")
        self.resize(560, 300)
        self._project = project
        self._library = library
        self.result_info: ExportResult | None = None

        self._build_ui()
        self._update_summary()

    def _build_ui(self) -> None:
        self.name_edit = QLineEdit(self._project.display_name, self)
        self.comment_edit = QLineEdit(self._project.comment, self)
        self.dir_edit = QLineEdit(self._project.output_name, self)
        self.dir_edit.setToolTip(
            "Directory name under ~/.local/share/icons. This is the name other "
            "programs use to refer to the theme."
        )

        self.base_box = QComboBox(self)
        for index in self._library:
            self.base_box.addItem(index.theme.display_name, index.theme.internal_name)
        position = self.base_box.findData(self._project.base_theme_name)
        if position >= 0:
            self.base_box.setCurrentIndex(position)

        self.mode_box = QComboBox(self)
        self.mode_box.addItem("Overlay — only my picks, inherit the rest", ExportMode.SPARSE)
        self.mode_box.addItem(
            "Self-contained — copy every icon in", ExportMode.STANDALONE
        )
        position = self.mode_box.findData(self._project.export_mode)
        if position >= 0:
            self.mode_box.setCurrentIndex(position)

        self.apply_after = QCheckBox("Make this the active icon theme afterwards", self)

        self.summary = QLabel(self)
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.RichText)

        form = QFormLayout()
        form.addRow("Theme name:", self.name_edit)
        form.addRow("Description:", self.comment_edit)
        form.addRow("Directory name:", self.dir_edit)
        form.addRow("Base theme:", self.base_box)
        form.addRow("Export as:", self.mode_box)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel, parent=self
        )
        self.export_button = buttons.addButton(
            "Export", QDialogButtonBox.ButtonRole.AcceptRole
        )
        buttons.rejected.connect(self.reject)
        self.export_button.clicked.connect(self._on_export)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.apply_after)
        layout.addWidget(self.summary)
        layout.addStretch(1)
        layout.addWidget(buttons)

        self.mode_box.currentIndexChanged.connect(self._update_summary)
        self.base_box.currentIndexChanged.connect(self._update_summary)
        self.dir_edit.textChanged.connect(self._update_summary)

    # -- summary ------------------------------------------------------------

    def _output_dir(self) -> Path:
        from ..core import paths

        name = self.dir_edit.text().strip() or self._project.output_name
        return paths.user_icons_dir() / name

    def _update_summary(self) -> None:
        picks = self._project.selection_count()
        mode = combo_enum(self.mode_box, ExportMode, ExportMode.SPARSE)
        target = self._output_dir()

        if mode is ExportMode.STANDALONE:
            base = self.base_box.currentData() or "the base theme"
            note = (
                f"Every icon from <b>{base}</b> and everything it inherits will be "
                "copied in, so the theme keeps working even if those themes are "
                "removed. This can take a while and use a few hundred MB."
            )
        else:
            base = self.base_box.currentData() or "hicolor"
            note = (
                f"Only your {picks:,} picked icon(s) are written; everything else "
                f"falls through to <b>{base}</b> via <code>Inherits</code>. Small "
                "and quick, but the base theme must stay installed."
            )

        self.summary.setText(f"{note}<br><br>Writing to <code>{target}</code>")

    # -- running ------------------------------------------------------------

    def _commit_settings(self) -> None:
        self._project.display_name = self.name_edit.text().strip() or "My Mix"
        self._project.comment = self.comment_edit.text().strip()
        self._project.theme_dir_name = self.dir_edit.text().strip()
        self._project.base_theme_name = self.base_box.currentData() or ""
        self._project.export_mode = combo_enum(
            self.mode_box, ExportMode, ExportMode.SPARSE
        )
        self._project.dirty = True

    def _on_export(self) -> None:
        self._commit_settings()
        target = self._output_dir()

        try:
            exporter.check_output_dir(target)
        except ExportError as exc:
            QMessageBox.warning(self, "Cannot export there", str(exc))
            return

        if target.exists() and any(target.iterdir()):
            answer = QMessageBox.question(
                self,
                "Replace existing theme?",
                f"{target} already holds a theme Icon Mixer created.\n\n"
                "Replace it with this export?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        outcome = self._run_export(target)

        # Reporting happens here, after the progress loop has fully unwound —
        # opening a message box from inside a worker signal handler nests it in
        # the progress dialog's event loop and triggers recursive repaints.
        if outcome.kind == "ok":
            self.result_info = outcome.result
            self._show_result(outcome.result)
        elif outcome.kind == "failed":
            QMessageBox.critical(self, "Export failed", outcome.message)
        elif outcome.kind == "cancelled":
            QMessageBox.information(
                self, "Export cancelled", "Nothing was written to disk."
            )

    def _run_export(self, target: Path) -> _Outcome:
        """Run the export in a worker thread, pumping a local event loop.

        The worker's signals are connected to *bound methods of this dialog*
        rather than closures. That matters: given a bare callable, PySide has no
        receiver to derive thread affinity from and ends up invoking the slot on
        the sender's thread — which would touch GUI objects from the worker
        thread and make ``thread.wait()`` wait on itself.
        """
        self._progress = QProgressDialog("Preparing…", "Cancel", 0, 100, self)
        self._progress.setWindowTitle("Exporting")
        self._progress.setWindowModality(Qt.WindowModality.WindowModal)
        self._progress.setMinimumDuration(0)
        self._progress.setAutoClose(False)
        self._progress.setAutoReset(False)

        self._loop = QEventLoop()
        self._thread = QThread(self)
        self._worker = _ExportWorker(self._project, self._library, target)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)

        self._outcome = _Outcome()
        self._settled = False

        self._worker.progress.connect(self._on_worker_progress)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.failed.connect(self._on_worker_failed)
        self._worker.cancelled.connect(self._on_worker_cancelled)
        # Cancel travels the other way *directly*: the worker thread is busy
        # copying files and will never process a queued event.
        self._progress.canceled.connect(
            self._worker.cancel, Qt.ConnectionType.DirectConnection
        )

        self._thread.start()
        self._progress.show()
        # A plain event loop rather than progress.exec(): if the export finishes
        # before a modal exec() starts, close() lands first and the modal loop
        # would never be woken again.
        self._loop.exec()
        self._settle("cancelled")  # no-op unless the loop ended some other way
        return self._outcome

    def _settle(self, kind: str, result: ExportResult | None = None, message: str = "") -> None:
        if self._settled:
            return
        self._settled = True
        self._outcome = _Outcome(kind=kind, result=result, message=message)
        self._thread.quit()
        self._thread.wait()
        self._progress.close()
        self._loop.quit()

    def _on_worker_progress(self, current: int, total: int, message: str) -> None:
        self._progress.setMaximum(max(total, 1))
        self._progress.setValue(min(current, total))
        self._progress.setLabelText(message)

    def _on_worker_finished(self, result: ExportResult) -> None:
        self._settle("ok", result=result)

    def _on_worker_failed(self, message: str) -> None:
        self._settle("failed", message=message)

    def _on_worker_cancelled(self) -> None:
        self._settle("cancelled")

    def _show_result(self, result: ExportResult) -> None:
        lines = [
            f"Wrote {result.icons_written:,} icon(s) as {result.files_written:,} file(s) "
            f"across {result.directories} director(ies).",
            f"Location: {result.output_dir}",
        ]
        if result.warnings:
            shown = result.warnings[:8]
            lines.append("")
            lines.append(f"{len(result.warnings)} warning(s):")
            lines.extend(f"  • {w}" for w in shown)
            if len(result.warnings) > len(shown):
                lines.append(f"  … and {len(result.warnings) - len(shown)} more")

        QMessageBox.information(self, "Export finished", "\n".join(lines))

        if self.apply_after.isChecked():
            run_apply(self._project.output_name, self)
        self.accept()


def run_apply(theme_name: str, parent: QWidget | None = None) -> bool:
    """Show what applying will do, then do it if the user agrees."""
    plan = apply_module.plan_apply(theme_name)
    if not plan.supported:
        QMessageBox.information(parent, "Apply the theme yourself", plan.manual_hint)
        return False

    answer = QMessageBox.question(
        parent,
        "Apply icon theme",
        f"Set '{theme_name}' as the active icon theme on {plan.desktop.value}?\n\n"
        f"This will run:\n{plan.describe()}",
    )
    if answer != QMessageBox.StandardButton.Yes:
        return False

    result = apply_module.apply_theme(theme_name)
    if result.ok:
        QMessageBox.information(parent, "Theme applied", result.message)
    else:
        detail = f"{result.message}\n\n{result.output}".strip()
        QMessageBox.warning(parent, "Could not apply theme", detail)
    return result.ok
