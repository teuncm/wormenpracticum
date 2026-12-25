"""Recent recordings, remembered layout, and quiet cancellation."""

import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox, QSplitter

from app.app_controller import AppController
from app.app_model import Change
from app.feature.analysis.analysis_settings import AnalysisSettings
from app.shared import data_dialog, data_io
from app.shared.constants import MAX_RECENT_RECORDINGS
from app.shared.recording_metadata import RecordingMetadata
from app.shared.recording_schema import FileDetails, RecordingDocument


@pytest.fixture
def messages(monkeypatch):
    shown = []

    def record(dialog):
        shown.append((dialog.windowTitle(), dialog.text()))
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr(QMessageBox, "exec", record)
    return shown


def _write_recording(path):
    raw = pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [0.1, 0.2]})
    document = RecordingDocument(
        FileDetails.current(path),
        RecordingMetadata(total_samples=2, sample_rate_hz=1000),
        None, None, AnalysisSettings(),
    )
    assert data_io.write_recording(path, raw, document) is None
    return path


def _recent_paths(controller):
    return [action.toolTip() for action in controller.app_view.recent_menu.actions()[:-2]]


def test_close_and_exit_require_explicit_discard(monkeypatch):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    view = controller.app_view
    view.show()
    raw = pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [0.1, 0.2]})
    controller.app_model.update_recording(raw)
    closed = []
    view.closing.connect(lambda: closed.append(True))
    dialogs = []

    def answer(dialog):
        dialogs.append(dialog)
        if len(dialogs) == 1:
            return QMessageBox.StandardButton.Cancel
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "exec", answer)
    assert not view.close()
    assert view.isVisible() and not closed
    assert len(dialogs) == 1
    dialog = dialogs[0]
    assert dialog.defaultButton() == dialog.button(QMessageBox.StandardButton.Cancel)
    assert "Recording data" in dialog.text()
    pd.testing.assert_frame_equal(controller.app_model.raw_data_df, raw)

    view.ui.actionExit.trigger()
    assert len(dialogs) == 2 and closed == [True]
    app.processEvents()


def test_filter_drafts_and_applied_filters_on_loaded_data(
    tmp_path, messages, apply_filter, monkeypatch
):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    view = controller.app_view
    model = controller.app_model
    editor = controller.filter_controller.controls
    path = _write_recording(tmp_path / "input.worm")
    controller.load_recording(str(path))
    assert not model.unsaved_changes()

    editor.auto_apply.setChecked(False)
    editor.remove_dc.setChecked(True)
    view.ui.actionNew.trigger()
    assert len(messages) == 1 and "Unapplied filter edits" in messages[-1][1]
    assert not view.close()
    assert "Unapplied filter edits" in messages[-1][1]
    assert editor.remove_dc.isChecked()

    apply_filter(controller.filter_controller)
    assert model.unsaved_changes() == Change.FILTER
    assert not view.close()
    assert "Filter settings" in messages[-1][1]
    assert "Unapplied" not in messages[-1][1]

    # Saving the applied filter must leave a newer draft intact.
    editor.invert_polarity.setChecked(True)
    monkeypatch.setattr(data_dialog, "show_save_dialog", lambda: str(path))
    controller.save_recording()
    assert not model.unsaved_changes()
    assert not view.close()
    assert "Unapplied filter edits" in messages[-1][1]
    editor.invert_polarity.setChecked(False)
    messages.clear()
    assert view.close()
    assert not messages
    app.processEvents()


def test_only_successful_recording_save_protects_new_samples(tmp_path, monkeypatch, messages):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    path = tmp_path / "run.worm"
    monkeypatch.setattr(data_dialog, "show_save_dialog", lambda: str(path))
    model.update_recording(pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [1.0, 2.0]}))

    with monkeypatch.context() as patch:
        patch.setattr(data_io, "write_recording", lambda *args: "Disk full")
        controller.save_recording()
    assert "Disk full" in messages[-1][1]
    assert model.unsaved_changes() == Change.RECORDING

    controller.save_recording()
    assert path.exists() and not model.unsaved_changes()
    assert controller.app_view.windowTitle().endswith("run.worm")
    controller.load_recording(str(path))
    model.analysis.set_zoom_position(1)
    assert not model.unsaved_changes()
    model.analysis.set_bounds("io", (1.0, 2.0))
    assert model.unsaved_changes() == Change.ANALYSIS
    model.analysis.set_bounds("io", (None, None))
    assert controller.app_view.close()
    app.processEvents()


@pytest.mark.parametrize("recent", [False, True])
def test_loading_recording_confirms_before_replacing_work(tmp_path, monkeypatch, recent):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    view = controller.app_view
    model = controller.app_model
    editor = controller.filter_controller.controls
    path = _write_recording(tmp_path / "old.worm")
    monkeypatch.setattr(data_dialog, "show_load_dialog", lambda: str(path))
    dialogs = []

    def answer(dialog):
        dialogs.append(dialog)
        if len(dialogs) == 1:
            return QMessageBox.StandardButton.Cancel
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "exec", answer)
    try:
        # Loading from the recent list and the picker must use the same guard.
        if recent:
            controller.load_recording(str(path))
            controller.load_recording(str(_write_recording(tmp_path / "other.worm")))
            load = view.recent_menu.actions()[1]
        else:
            load = view.ui.actionLoad_data
        assert not dialogs

        raw = pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [5.0, 6.0]})
        model.update_recording(raw)
        editor.auto_apply.setChecked(False)
        editor.remove_dc.setChecked(True)
        view.set_current_tab(controller.protocol_view)
        title = view.windowTitle()
        tab = view.ui.tabWidget.currentWidget()
        recent_paths = _recent_paths(controller)

        load.trigger()
        assert len(dialogs) == 1
        warning = dialogs[0]
        assert warning.defaultButton() == warning.button(QMessageBox.StandardButton.Cancel)
        assert "Recording data" in warning.text()
        assert "Unapplied filter edits" in warning.text()
        assert editor.remove_dc.isChecked()
        assert view.windowTitle() == title
        assert view.ui.tabWidget.currentWidget() is tab
        assert _recent_paths(controller) == recent_paths
        pd.testing.assert_frame_equal(model.raw_data_df, raw)

        load.trigger()
        assert len(dialogs) == 2
        pd.testing.assert_frame_equal(model.raw_data_df, pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [0.1, 0.2]}))
        assert view.ui.tabWidget.currentWidget() is controller.preview_view.parentWidget()
        assert _recent_paths(controller)[0] == str(path.absolute())
        assert not model.unsaved_changes()
        assert not controller.filter_controller.has_unapplied_changes()
    finally:
        view.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("kind", ["raw", "filtered"])
def test_export_preserves_samples_and_unsaved_changes(kind, tmp_path, messages, apply_filter, monkeypatch):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    raw = pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [1.0, 2.0]})
    model.update_recording(raw)
    editor = controller.filter_controller.controls
    editor.auto_apply.setChecked(False)
    editor.remove_dc.setChecked(True)
    apply_filter(controller.filter_controller)
    filtered = model.filtered_data_df
    assert not raw.equals(filtered)
    try:
        # A pending filter change must not affect the exported samples.
        editor.remove_dc.setChecked(False)
        path = tmp_path / f"{kind}.csv"
        monkeypatch.setattr(data_dialog, "show_export_dialog", lambda title: str(path))
        title = controller.app_view.windowTitle()
        getattr(controller.app_view.ui, f"actionExport_{kind}_data").trigger()
        assert messages == [(f"{kind.capitalize()} data exported", str(path))]
        expected = filtered if kind == "filtered" else raw
        pd.testing.assert_frame_equal(pd.read_csv(path, dtype=float), expected)
        pd.testing.assert_frame_equal(model.raw_data_df, raw)
        assert not path.with_suffix(".json").exists()
        assert not _recent_paths(controller)
        assert controller.app_view.windowTitle() == title
        pd.testing.assert_frame_equal(model.filtered_data_df, filtered)
        assert model.unsaved_changes() == Change.RECORDING | Change.FILTER
    finally:
        controller.app_view.deleteLater()
        app.processEvents()


def test_loading_recordings_lists_them_most_recent_first(tmp_path, messages):
    app = QApplication.instance() or QApplication([])
    first = _write_recording(tmp_path / "first.worm")
    second = _write_recording(tmp_path / "second.worm")
    controller = AppController()
    try:
        view = controller.app_view
        actions = view.ui.menuFile.actions()
        assert actions[:2] == [view.ui.actionNew, view.recent_menu.menuAction()]
        assert actions[2].isSeparator()
        assert view.ui.actionLoad_data.text() == "Load recording..."
        assert view.ui.actionSave_data.text() == "Save recording..."
        raw_index = actions.index(view.ui.actionExport_raw_data)
        assert actions[raw_index + 1] == view.ui.actionExport_filtered_data
        assert actions[raw_index + 1].text() == "Export filtered data as CSV..."
        assert not any("metadata" in action.text().lower() for action in actions)
        assert not view.recent_menu.isEnabled()
        controller.load_recording(str(first))
        controller.load_recording(str(second))
        controller.load_recording(str(first))

        assert _recent_paths(controller) == [str(first.absolute()), str(second.absolute())]
        assert controller.app_view.recent_menu.isEnabled()

        # Choosing an entry loads that recording.
        controller.app_view.recent_menu.actions()[1].trigger()
        assert controller.app_model.recording_metadata["recording_file"] == second.name
        assert _recent_paths(controller)[0] == str(second.absolute())

        # A fresh controller reads the same list back from settings.
        restored = AppController()
        try:
            assert _recent_paths(restored) == _recent_paths(controller)
        finally:
            restored.app_view.close()
        assert messages == []
    finally:
        controller.app_view.close()
        app.processEvents()


def test_old_csv_entries_are_hidden_from_recent_recordings(tmp_path, messages):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    path = _write_recording(tmp_path / "trial.worm")
    entries = [str(tmp_path / "old.csv"), str(path)]
    controller.settings.setValue("files/recent_recordings", entries)
    restored = AppController()
    try:
        assert _recent_paths(restored) == [str(path)]
        assert not messages
    finally:
        restored.app_view.close()
        controller.app_view.close()
        app.processEvents()


def test_recent_list_is_capped_and_can_be_cleared(tmp_path, messages):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    try:
        for index in range(MAX_RECENT_RECORDINGS + 2):
            controller.load_recording(str(_write_recording(tmp_path / f"r{index}.worm")))
        assert len(_recent_paths(controller)) == MAX_RECENT_RECORDINGS

        controller.app_view.recent_menu.actions()[-1].trigger()
        assert controller.app_view.recent_menu.actions() == []
        assert not controller.app_view.recent_menu.isEnabled()
    finally:
        controller.app_view.close()
        app.processEvents()


def test_missing_recent_recording_is_reported_and_removed(tmp_path, messages):
    app = QApplication.instance() or QApplication([])
    path = _write_recording(tmp_path / "moved.worm")
    controller = AppController()
    try:
        controller.load_recording(str(path))
        path.unlink()
        controller.app_view.recent_menu.actions()[0].trigger()

        assert messages and messages[0][0] == "Load recording"
        assert controller.app_view.recent_menu.actions() == []
    finally:
        controller.app_view.close()
        app.processEvents()


def test_analysis_tabs_share_plot_divider():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    window = controller.app_view
    views = (
        controller.analyze_io_view,
        controller.analyze_speed_view,
        controller.analyze_tetanus_view,
    )
    try:
        window.show()
        for view in views:
            window.set_current_tab(view)
            app.processEvents()
            top, bottom = view.plot_splitter.sizes()
            assert abs(top - bottom) <= 1

        splitter = views[-1].plot_splitter
        splitter.moveSplitter(top - 50, 1)
        expected = splitter.sizes()
        assert expected[0] < expected[1]
        for view in views:
            window.set_current_tab(view)
            app.processEvents()
            assert view.plot_splitter.sizes() == expected
    finally:
        window.close()
        app.processEvents()


def test_start_maximized_overrides_saved_geometry_on_next_launch(monkeypatch):
    app = QApplication.instance() or QApplication([])
    for expected in (True, False, True):
        controller = AppController()
        monkeypatch.setattr(controller.device_poller, "start", lambda: None)
        try:
            controller.start()
            app.processEvents()
            option = controller.preferences_view.start_maximized
            assert option.isChecked() == expected
            assert controller.app_view.isMaximized() == expected

            option.click()
            assert controller.app_view.isMaximized() == expected
        finally:
            controller.app_view.close()
            app.processEvents()


def test_restart_opens_design_and_restores_window_and_splitters():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    controller.app_view.set_current_tab(controller.analyze_speed_view)
    splitter = controller.app_view.findChild(QSplitter, "speedPlotSplitter")
    assert splitter is not None
    controller.app_view.show()
    # Stay inside the 800x800 virtual screen used by the offscreen test platform.
    controller.app_view.setGeometry(20, 40, 700, 600)
    app.processEvents()
    geometry = controller.app_view.geometry()
    # Older installs may still have the previous session's tab in settings.
    controller.settings.setValue("layout/tab", "4b. Speed")
    splitter.setSizes([100, 300])
    sizes = splitter.sizes()
    controller.app_view.close()
    app.processEvents()

    restored = AppController()
    try:
        tabs = restored.app_view.ui.tabWidget
        restored.app_view.show()
        app.processEvents()
        assert tabs.tabText(tabs.currentIndex()) == "1. Design"
        assert restored.app_view.geometry() == geometry
        restored.app_view.set_current_tab(restored.analyze_speed_view)
        app.processEvents()
        restored_splitter = restored.app_view.findChild(QSplitter, "speedPlotSplitter")
        assert restored_splitter.sizes() == sizes
        restored.app_view.set_current_tab(restored.analyze_io_view)
        app.processEvents()
        assert restored.analyze_io_view.plot_splitter.sizes() == sizes
    finally:
        restored.app_view.close()
        app.processEvents()


@pytest.mark.parametrize(
    ("method", "chooser"),
    [
        ("save_stimulus_state", "show_save_json_dialog"),
        ("load_stimulus_state", "show_load_json_dialog"),
        ("save_protocol_state", "show_save_json_dialog"),
        ("load_protocol_state", "show_load_json_dialog"),
    ],
)
def test_cancelling_a_settings_file_dialog_shows_nothing(monkeypatch, messages, method, chooser):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    monkeypatch.setattr(data_dialog, chooser, lambda: None)
    try:
        getattr(controller, method)()
        assert messages == []
    finally:
        controller.app_view.close()
        app.processEvents()


def test_window_title_names_the_loaded_recording(tmp_path, monkeypatch, messages):
    app = QApplication.instance() or QApplication([])
    path = _write_recording(tmp_path / "worm 3.worm")
    controller = AppController()
    view = controller.app_view
    model = controller.app_model

    try:
        view.set_current_tab(controller.stimulus_view)
        assert view.windowTitle() == "Wormenpracticum"

        controller.load_recording(str(path))
        assert view.windowTitle() == "Wormenpracticum - worm 3.worm"
        view.set_current_tab(controller.analyze_io_view)
        assert view.windowTitle() == "Wormenpracticum - worm 3.worm"

        # Filtering keeps the same recording, so the name stays.
        data = model.raw_data_df
        filtered = data.copy()
        filtered["pin1"] *= 2
        model.update_filtered_data(filtered)
        assert view.windowTitle() == "Wormenpracticum - worm 3.worm"

        # Saving under another name renames the recording.
        saved = tmp_path / "renamed.worm"
        monkeypatch.setattr(data_dialog, "show_save_dialog", lambda: str(saved))
        controller.save_recording()
        assert view.windowTitle() == "Wormenpracticum - renamed.worm"

        # A new recording from the DAQ has no file yet.
        model.update_recording(data.copy(), {}, {})
        assert view.windowTitle() == "Wormenpracticum - Unsaved recording"

        model.clear_recording()
        assert view.windowTitle() == "Wormenpracticum"
    finally:
        view.close()
        app.processEvents()


def test_secondary_plot_markers_share_one_style():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    try:
        items = [
            controller.analyze_io_view.response_plot.response_points,
            controller.analyze_speed_view.timing_points,
            controller.analyze_tetanus_view.response_plot.points,
        ]
        keys = ("symbol", "size", "hoverable", "hoverSize")
        styles = [
            (
                *(item.opts[key] for key in keys),
                item.opts["pen"].color().name(),
                item.opts["brush"].color().name(),
                item.zValue(),
            )
            for item in items
        ]
        assert styles[0] == ("o", 9, True, 12, "#234f77", "#397db4", 10)
        assert styles[1:] == [styles[0], styles[0]]
    finally:
        controller.app_view.close()
        app.processEvents()
