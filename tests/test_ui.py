"""Widget-level tests against the synthetic themes, run on the offscreen platform.

These build the real model, browser and candidate panel — not ``MainWindow``,
which reaches out to the system's installed themes and would make the suite
depend on the machine it runs on.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from icon_mixer.core import index_parser
from icon_mixer.core.library import Library
from icon_mixer.core.project import MixProject, Selection

pytestmark = pytest.mark.usefixtures("qapp")


@pytest.fixture
def library(breeze_like: Path, kora_like: Path) -> Library:
    lib = Library()
    lib.add(index_parser.load_theme(breeze_like), use_cache=False)
    lib.add(index_parser.load_theme(kora_like), use_cache=False)
    return lib


@pytest.fixture
def project(library: Library) -> MixProject:
    return MixProject(
        display_name="Test Mix",
        base_theme_name="breezish",
        sources=library.theme_ids(),
    )


@pytest.fixture
def loader(qapp):
    from icon_mixer.ui.icon_loader import IconLoader

    instance = IconLoader()
    yield instance
    instance.shutdown()


@pytest.fixture
def browser(library: Library, project: MixProject, loader):
    from icon_mixer.ui.browser import IconBrowser

    return IconBrowser(library, project, loader)


# -- rendering --------------------------------------------------------------


def test_renders_svg_and_png(breeze_like: Path, adwaita_like: Path, qapp) -> None:
    from icon_mixer.ui.icon_loader import render_image

    svg = render_image(breeze_like / "apps" / "48" / "firefox.svg", 64)
    assert svg is not None and not svg.isNull()
    assert (svg.width(), svg.height()) == (64, 64)

    png = render_image(adwaita_like / "16x16" / "apps" / "firefox.png", 32)
    assert png is not None and not png.isNull()


def test_render_returns_none_for_garbage(tmp_path: Path, qapp) -> None:
    from icon_mixer.ui.icon_loader import render_image

    broken = tmp_path / "broken.svg"
    broken.write_text("this is not svg", encoding="utf-8")
    assert render_image(broken, 48) is None


def test_loader_caches_blocking_renders(breeze_like: Path, loader) -> None:
    path = breeze_like / "apps" / "48" / "firefox.svg"
    assert loader.cached(path, 48) is None

    first = loader.blocking(path, 48)
    assert first is not None
    assert loader.cached(path, 48) is not None
    assert loader.blocking(path, 48) is first


def test_loader_placeholder_is_reused(loader) -> None:
    assert loader.placeholder(48) is loader.placeholder(48)


# -- model ------------------------------------------------------------------


def test_model_lists_the_union_of_names(library, project, loader) -> None:
    from icon_mixer.ui.icon_model import IconNameModel

    model = IconNameModel(library, project, loader)
    model.reload()
    names = {model.name_at(row) for row in range(model.rowCount())}
    assert {"firefox", "folder", "edit-copy", "thunderbird"} <= names


def test_model_previews_the_base_theme_then_the_pick(library, project, loader) -> None:
    from icon_mixer.ui.icon_model import IconNameModel

    model = IconNameModel(library, project, loader)
    model.reload()

    base = model.effective_entry("firefox")
    assert base.theme_id == library.by_internal_name("breezish").theme_id
    assert "base" in model.source_label("firefox")

    kora = library.by_internal_name("korish")
    project.select("firefox", Selection.from_theme(kora.theme_id))
    assert model.effective_entry("firefox").theme_id == kora.theme_id
    assert model.source_label("firefox") == "Korish"


def test_model_marks_names_the_theme_would_not_contain(library, project, loader) -> None:
    from icon_mixer.ui.icon_model import IconNameModel

    model = IconNameModel(library, project, loader)
    model.reload()

    # breezish is the base and has no thunderbird; korish does.
    assert not model.in_theme("thunderbird")
    assert model.preview_entry("thunderbird") is not None  # still previewable
    assert model.in_theme("firefox")

    project.select("thunderbird", Selection.from_theme(
        library.by_internal_name("korish").theme_id
    ))
    assert model.in_theme("thunderbird")


def test_model_filters_by_text_context_and_picks(library, project, loader) -> None:
    from icon_mixer.ui.icon_model import BrowserFilter, IconNameModel, PickFilter

    model = IconNameModel(library, project, loader)
    model.reload()
    total = model.rowCount()

    model.set_filter(BrowserFilter(text="fire"))
    assert [model.name_at(r) for r in range(model.rowCount())] == ["firefox"]

    # Tokens match across separators: "edit copy" finds "edit-copy".
    model.set_filter(BrowserFilter(text="edit copy"))
    assert [model.name_at(r) for r in range(model.rowCount())] == ["edit-copy"]

    model.set_filter(BrowserFilter(context="Places"))
    assert [model.name_at(r) for r in range(model.rowCount())] == ["folder"]

    project.select("folder", Selection.from_theme(library.theme_ids()[1]))
    model.set_filter(BrowserFilter(picks=PickFilter.PICKED))
    assert [model.name_at(r) for r in range(model.rowCount())] == ["folder"]

    model.set_filter(BrowserFilter(picks=PickFilter.UNPICKED))
    assert model.rowCount() == total - 1
    assert "folder" not in {model.name_at(r) for r in range(model.rowCount())}


def test_model_filters_by_source_theme(library, project, loader) -> None:
    from icon_mixer.ui.icon_model import BrowserFilter, IconNameModel

    model = IconNameModel(library, project, loader)
    model.reload()

    kora_id = library.by_internal_name("korish").theme_id
    model.set_filter(BrowserFilter(theme_id=kora_id))
    names = {model.name_at(r) for r in range(model.rowCount())}
    assert names == {"firefox", "thunderbird", "folder"}


# -- browser ----------------------------------------------------------------


def test_browser_search_is_debounced_then_applied(browser, qapp) -> None:
    from PySide6.QtCore import QCoreApplication, QEventLoop

    total = browser.model.rowCount()
    browser.search.setText("fire")
    # The filter must not have run yet — that is the whole point of the debounce.
    assert browser.model.rowCount() == total

    browser._debounce.setInterval(0)
    browser._debounce.start()
    QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 200)
    assert browser.model.rowCount() == 1


def test_browser_view_mode_toggle_keeps_selection(browser) -> None:
    from PySide6.QtWidgets import QListView

    assert browser.select_name("folder")
    assert browser.current_name() == "folder"

    browser._apply_view_mode(grid=False)
    assert browser.view.viewMode() == QListView.ViewMode.ListMode
    assert browser.current_name() == "folder"

    browser._apply_view_mode(grid=True)
    assert browser.view.viewMode() == QListView.ViewMode.IconMode
    assert browser.current_name() == "folder"


def test_browser_preview_size_updates_model_and_grid(browser) -> None:
    from icon_mixer.ui.browser import PREVIEW_SIZES
    from icon_mixer.ui.icon_model import grid_cell_size

    browser.size_slider.setValue(PREVIEW_SIZES.index(128))
    assert browser.preview_size() == 128
    assert browser.model.preview_size() == 128
    assert browser.view.gridSize() == grid_cell_size(128)


def test_browser_context_filter_narrows_rows(browser) -> None:
    browser.set_context("Places")
    assert browser.model.rowCount() == 1
    browser.set_context(None)
    assert browser.model.rowCount() > 1


# -- candidates -------------------------------------------------------------


def test_candidate_panel_lists_base_plus_every_provider(
    library, project, loader
) -> None:
    from icon_mixer.ui.candidates import CandidatePanel

    panel = CandidatePanel(library, project, loader)
    panel.set_icon_name("firefox")

    labels = [panel.tiles.item(i).text() for i in range(panel.tiles.count())]
    assert labels[0].startswith("Base")
    assert "Breezish" in labels
    assert "Korish" in labels


def test_candidate_click_emits_a_selection(library, project, loader) -> None:
    from icon_mixer.ui.candidates import CandidatePanel

    panel = CandidatePanel(library, project, loader)
    panel.set_icon_name("firefox")

    received: list = []
    panel.selection_made.connect(lambda name, sel: received.append((name, sel)))

    kora_id = library.by_internal_name("korish").theme_id
    tile = next(
        panel.tiles.item(i)
        for i in range(panel.tiles.count())
        if panel.tiles.item(i).data(0x0100) == kora_id  # Qt.UserRole
    )
    panel._on_tile_chosen(tile)

    assert received == [("firefox", Selection.from_theme(kora_id, None))]


def test_candidate_clear_emits_none(library, project, loader) -> None:
    from icon_mixer.ui.candidates import CandidatePanel

    project.select("firefox", Selection.from_theme(library.theme_ids()[1]))
    panel = CandidatePanel(library, project, loader)
    panel.set_icon_name("firefox")

    received: list = []
    panel.selection_made.connect(lambda name, sel: received.append((name, sel)))
    panel._on_clear()

    assert received == [("firefox", None)]


def test_candidate_panel_handles_a_name_nobody_provides(library, project, loader) -> None:
    from icon_mixer.ui.candidates import CandidatePanel

    panel = CandidatePanel(library, project, loader)
    panel.set_icon_name("nonexistent-icon")
    assert panel.tiles.count() == 0
    assert "No loaded theme" in panel.subtitle.text()


# -- borrowing another icon name --------------------------------------------


def test_model_previews_a_borrowed_pick(library, project, loader) -> None:
    from icon_mixer.ui.icon_model import IconNameModel

    model = IconNameModel(library, project, loader)
    model.reload()

    kora = library.by_internal_name("korish")
    project.select(
        "mail-client", Selection.from_theme(kora.theme_id, source_name="thunderbird")
    )

    entry = model.effective_entry("mail-client")
    assert entry is not None
    assert entry.name == "thunderbird"
    assert entry.theme_id == kora.theme_id
    assert model.source_label("mail-client") == "Korish · thunderbird"
    assert model.in_theme("mail-client")


def test_candidate_panel_shows_the_borrowed_tile(library, project, loader) -> None:
    from icon_mixer.ui.candidates import BORROWED_TILE, CandidatePanel

    kora = library.by_internal_name("korish")
    project.select(
        "firefox", Selection.from_theme(kora.theme_id, source_name="thunderbird")
    )

    panel = CandidatePanel(library, project, loader)
    panel.set_icon_name("firefox")

    payloads = [
        panel.tiles.item(i).data(0x0100) for i in range(panel.tiles.count())
    ]
    assert BORROWED_TILE in payloads
    borrowed = panel.tiles.item(payloads.index(BORROWED_TILE))
    assert borrowed.isSelected()
    assert "thunderbird" in borrowed.text()
    assert "as 'thunderbird'" in panel.subtitle.text()


def test_picking_a_normal_tile_clears_a_borrow(library, project, loader) -> None:
    from icon_mixer.ui.candidates import CandidatePanel

    kora = library.by_internal_name("korish")
    project.select(
        "firefox", Selection.from_theme(kora.theme_id, source_name="thunderbird")
    )
    panel = CandidatePanel(library, project, loader)
    panel.set_icon_name("firefox")

    received: list = []
    panel.selection_made.connect(lambda name, sel: received.append(sel))

    breeze_id = library.by_internal_name("breezish").theme_id
    tile = next(
        panel.tiles.item(i)
        for i in range(panel.tiles.count())
        if panel.tiles.item(i).data(0x0100) == breeze_id
    )
    panel._on_tile_chosen(tile)

    assert len(received) == 1
    assert not received[0].is_borrowed


def test_borrow_dialog_lists_providers_of_another_name(library, loader, qapp) -> None:
    from icon_mixer.ui.borrow_dialog import BorrowIconDialog

    dialog = BorrowIconDialog(library, loader, "mail-client")
    dialog.search.setText("thunderbird")
    dialog._refilter()

    names = [dialog.names.item(i).text() for i in range(dialog.names.count())]
    assert names == ["thunderbird"]

    themes = [dialog.tiles.item(i).text() for i in range(dialog.tiles.count())]
    assert themes == ["Korish"]

    dialog._accept_choice()
    assert dialog.result_choice == (
        library.by_internal_name("korish").theme_id,
        "thunderbird",
    )


def test_borrow_dialog_excludes_the_target_itself(library, loader, qapp) -> None:
    from icon_mixer.ui.borrow_dialog import BorrowIconDialog

    dialog = BorrowIconDialog(library, loader, "firefox")
    dialog.search.setText("f")
    dialog._refilter()

    names = [dialog.names.item(i).text() for i in range(dialog.names.count())]
    assert "firefox" not in names
    assert "folder" in names


def test_borrow_dialog_seeds_from_the_target_name(library, loader, qapp) -> None:
    from icon_mixer.ui.borrow_dialog import BorrowIconDialog

    # The longest token of "edit-copy-thing" seeds the search, so related
    # names surface without the user typing anything.
    dialog = BorrowIconDialog(library, loader, "copy-thunderbird")
    names = [dialog.names.item(i).text() for i in range(dialog.names.count())]
    assert "thunderbird" in names


# -- category rules ---------------------------------------------------------


def test_model_previews_and_labels_a_rule(library, project, loader) -> None:
    from icon_mixer.ui.icon_model import IconNameModel

    model = IconNameModel(library, project, loader)
    model.reload()
    kora = library.by_internal_name("korish")

    assert "base" in model.source_label("folder")

    project.set_context_rule("Places", kora.theme_id)
    assert model.effective_entry("folder").theme_id == kora.theme_id
    assert model.source_label("folder") == "Korish (Places rule)"
    # An unruled category is unaffected.
    assert "base" in model.source_label("edit-copy")


def test_rule_role_distinguishes_rules_from_picks(library, project, loader) -> None:
    from icon_mixer.ui.icon_model import PICKED_ROLE, RULE_ROLE, IconNameModel

    kora = library.by_internal_name("korish")
    project.set_context_rule("Places", kora.theme_id)

    model = IconNameModel(library, project, loader)
    model.reload()
    row = model.index(model.row_of("folder"))

    assert row.data(RULE_ROLE) is True
    assert row.data(PICKED_ROLE) is False  # a rule is not an individual pick

    project.select("folder", Selection.from_theme(kora.theme_id))
    assert row.data(PICKED_ROLE) is True
    assert row.data(RULE_ROLE) is False


def test_picked_filter_counts_rule_covered_icons(library, project, loader) -> None:
    from icon_mixer.ui.icon_model import BrowserFilter, IconNameModel, PickFilter

    model = IconNameModel(library, project, loader)
    model.reload()
    total = model.rowCount()

    kora = library.by_internal_name("korish")
    project.set_context_rule("Applications", kora.theme_id)

    model.set_filter(BrowserFilter(picks=PickFilter.PICKED))
    assert {model.name_at(r) for r in range(model.rowCount())} == {
        "firefox",
        "thunderbird",
    }

    model.set_filter(BrowserFilter(picks=PickFilter.UNPICKED))
    assert model.rowCount() == total - 2


def test_candidate_panel_explains_an_active_rule(library, project, loader) -> None:
    from icon_mixer.ui.candidates import BASE_TILE, CandidatePanel

    kora = library.by_internal_name("korish")
    project.set_context_rule("Places", kora.theme_id)

    panel = CandidatePanel(library, project, loader)
    panel.set_icon_name("folder")

    default_tile = panel.tiles.item(0)
    assert default_tile.data(0x0100) == BASE_TILE
    assert "Places rule" in default_tile.text()
    assert "Korish" in default_tile.text()
    assert default_tile.isSelected()
    assert "Places rule" in panel.subtitle.text()


def test_rules_dialog_sets_and_clears_rules(library, project, qapp) -> None:
    from icon_mixer.ui.category_rules import CategoryRulesDialog

    dialog = CategoryRulesDialog(project, library)
    kora = library.by_internal_name("korish")

    combo = dialog._combos["Places"]
    combo.setCurrentIndex(combo.findData(kora.theme_id))

    assert dialog.changed
    assert project.context_rule("Places") == kora.theme_id
    assert "1 rule(s) covering 1 icon(s)" in dialog.summary.text()

    combo.setCurrentIndex(0)  # back to "Base theme"
    assert project.context_rule("Places") is None
    assert "No category rules" in dialog.summary.text()


def test_rules_dialog_only_offers_themes_with_that_category(library, project, qapp) -> None:
    from icon_mixer.ui.category_rules import CategoryRulesDialog

    dialog = CategoryRulesDialog(project, library)
    kora = library.by_internal_name("korish")

    # korish has no Actions icons, so it must not be offered for that row.
    actions = dialog._combos["Actions"]
    assert actions.findData(kora.theme_id) == -1
    # ...but it does have Places icons.
    assert dialog._combos["Places"].findData(kora.theme_id) > 0


def test_rules_dialog_shows_coverage_counts(library, project, qapp) -> None:
    from icon_mixer.ui.category_rules import COLUMN_COUNT, CategoryRulesDialog

    kora = library.by_internal_name("korish")
    project.set_context_rule("Applications", kora.theme_id)

    dialog = CategoryRulesDialog(project, library)
    row = dialog._contexts.index("Applications")
    assert dialog.table.item(row, COLUMN_COUNT).text() == "2"

    places_row = dialog._contexts.index("Places")
    assert dialog.table.item(places_row, COLUMN_COUNT).text() == "—"


def test_adopting_a_project_carries_every_field() -> None:
    """Guards the New/Open path: a forgotten field leaks state between mixes."""
    import dataclasses

    from icon_mixer.core.project import MixProject
    from icon_mixer.ui.main_window import MainWindow

    transient = {"dirty"}
    persisted = {f.name for f in dataclasses.fields(MixProject)} - transient
    assert set(MainWindow._PROJECT_FIELDS) == persisted


def test_rules_dialog_clear_all(library, project, qapp) -> None:
    from icon_mixer.ui.category_rules import CategoryRulesDialog

    kora = library.by_internal_name("korish")
    project.set_context_rule("Places", kora.theme_id)
    project.set_context_rule("Applications", kora.theme_id)

    dialog = CategoryRulesDialog(project, library)
    dialog._clear_all()

    assert project.rule_count() == 0
    assert all(c.currentIndex() == 0 for c in dialog._combos.values())


# -- enums across the Qt boundary -------------------------------------------


def test_str_enums_survive_a_combo_round_trip(qapp) -> None:
    """PySide flattens ``str``-subclass enums to plain ``str`` in item data.

    Without conversion every ``is`` comparison downstream silently fails — which
    once made the picked/unpicked filter a no-op and turned self-contained
    exports back into overlay exports.
    """
    from PySide6.QtWidgets import QComboBox

    from icon_mixer.core.project import ExportMode
    from icon_mixer.ui.qtutil import combo_enum

    combo = QComboBox()
    combo.addItem("overlay", ExportMode.SPARSE)
    combo.addItem("self-contained", ExportMode.STANDALONE)
    combo.setCurrentIndex(1)

    assert combo.currentData() is not ExportMode.STANDALONE  # the trap
    assert combo_enum(combo, ExportMode, ExportMode.SPARSE) is ExportMode.STANDALONE


def test_combo_enum_falls_back_on_junk(qapp) -> None:
    from PySide6.QtWidgets import QComboBox

    from icon_mixer.core.project import ExportMode
    from icon_mixer.ui.qtutil import combo_enum

    combo = QComboBox()
    combo.addItem("nonsense", "not-a-mode")
    assert combo_enum(combo, ExportMode, ExportMode.SPARSE) is ExportMode.SPARSE


def test_browser_pick_filter_actually_filters(browser, project, library) -> None:
    from icon_mixer.ui.icon_model import PickFilter

    total = browser.model.rowCount()
    project.select("folder", Selection.from_theme(library.theme_ids()[1]))

    browser.picks_filter.setCurrentIndex(
        browser.picks_filter.findData(PickFilter.PICKED)
    )
    browser._refilter()
    assert browser.model.rowCount() == 1
    assert browser.model.name_at(0) == "folder"

    browser.picks_filter.setCurrentIndex(
        browser.picks_filter.findData(PickFilter.UNPICKED)
    )
    browser._refilter()
    assert browser.model.rowCount() == total - 1


def test_browser_background_choice_reaches_the_delegate(browser) -> None:
    from icon_mixer.ui.icon_model import PreviewBackground

    browser.background.setCurrentIndex(
        browser.background.findData(PreviewBackground.DARK)
    )
    assert browser.delegate._background is PreviewBackground.DARK


def test_export_dialog_commits_the_chosen_mode(library, project, qapp) -> None:
    from icon_mixer.core.project import ExportMode
    from icon_mixer.ui.export_dialog import ExportDialog

    dialog = ExportDialog(project, library)
    dialog.mode_box.setCurrentIndex(dialog.mode_box.findData(ExportMode.STANDALONE))
    dialog._commit_settings()

    assert project.export_mode is ExportMode.STANDALONE
    assert "everything it inherits" in dialog.summary.text()


# -- threaded export --------------------------------------------------------


def test_threaded_export_completes(library, project, isolated_xdg, qapp) -> None:
    """The worker/QThread/progress-loop path, not just ``exporter.export``."""
    from icon_mixer.ui.export_dialog import ExportDialog

    project.select(
        "folder", Selection.from_theme(library.by_internal_name("korish").theme_id)
    )
    dialog = ExportDialog(project, library)
    target = isolated_xdg / "data" / "icons" / "threaded-mix"

    outcome = dialog._run_export(target)

    assert outcome.kind == "ok", f"{outcome.kind}: {outcome.message}"
    assert outcome.result.icons_written == 1
    assert (target / "places" / "scalable" / "folder.svg").is_file()


def test_threaded_export_reports_failure(library, project, isolated_xdg, qapp) -> None:
    from icon_mixer.ui.export_dialog import ExportDialog

    dialog = ExportDialog(project, library)  # no picks at all
    target = isolated_xdg / "data" / "icons" / "never-written"
    outcome = dialog._run_export(target)

    assert outcome.kind == "failed"
    assert "Nothing to export" in outcome.message
    assert not target.exists()
