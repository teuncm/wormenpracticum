import json
import os
from datetime import datetime
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest
from PySide6.QtCore import QEvent, QEventLoop, QTimer
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import (
    QApplication,
    QMessageBox,
    QPushButton,
    QToolButton,
    QWidgetAction,
)

from app.app_controller import AppController
from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.acquisition.protocol_view import PinStateButton
from app.feature.filter.filter_config import FilterConfig
from app.feature.filter.filter_controls import FilterControls
from app.feature.stimulus.pulse import Pulse
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.shared import data_dialog, data_io
from app.shared.constants import (
    DEFAULT_FILTER_CONFIG,
    DEFAULT_PROTOCOL_CONFIG,
    DEFAULT_STIMULUS_CONFIG,
    TITLE_LABEL_POINT_SIZE_INCREASE,
)
from tools.worm_recording_gen import gen_dummy_recording


def test_closing_main_window_destroys_owned_windows():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    windows = (
        controller.app_view,
        controller.about_view,
        controller.debug_view,
        controller.preferences_view,
    )
    destroyed = [QSignalSpy(window.destroyed) for window in windows]

    controller.start()
    controller.show_debug_view()
    controller.debug_view.close()
    controller.show_debug_view()
    assert controller.debug_view.isVisible()

    controller.app_view.close()
    # Tests outside app.exec() need to deliver the close-triggered deletion explicitly.
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    assert all(spy.count() == 1 for spy in destroyed)


def test_metadata_menu_save_load_preserves_samples_and_refreshes_analysis(
    monkeypatch, tmp_path
):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    filename = tmp_path / "standalone.json"
    monkeypatch.setattr(data_dialog, "show_save_json_dialog", lambda: str(filename))
    monkeypatch.setattr(data_dialog, "show_load_json_dialog", lambda: str(filename))
    data, payload = gen_dummy_recording(0.01, 3, 4)
    model = controller.app_model
    model.update_recording(
        data, payload["metadata"] | {"file": "legacy-recording"}, payload["experiment_config"]
    )
    filtered = data.copy()
    filtered["ai0_(V)"] *= 2
    model.update_filtered_data(filtered)
    settings = model.export_state()
    try:
        controller.app_view.ui.actionSave_metadata.trigger()
        saved = data_io.read_metadata(filename)
        assert isinstance(saved, dict), saved
        assert set(saved) == {"metadata", "experiment_config", "stim_config"}
        assert saved["stim_config"] == payload["stim_config"]
        assert saved["experiment_config"] == payload["experiment_config"]
        assert saved["metadata"]["file"] == "legacy-recording.csv"
        assert saved["metadata"]["metadata_file"] == "standalone.json"
        for key, value in payload["metadata"].items():
            assert saved["metadata"][key] == value
        model.update_recording_metadata({}, {})
        assert controller.analyze_speed_view.ui.stimulusComboBox.count() == 0

        # Older JSON files did not include their own name.
        legacy_metadata = saved["metadata"].copy()
        del legacy_metadata["metadata_file"]
        assert not data_io.write_metadata(filename, saved | {"metadata": legacy_metadata})
        controller.app_view.ui.actionLoad_metadata.trigger()
        assert model.experiment_metadata == saved["metadata"]
        assert model.experiment_config == saved["experiment_config"]
        assert model.raw_data_df is data
        assert model.filtered_data_df is filtered
        assert model.export_state() == settings
        controller.app_view.set_current_tab(controller.analyze_io_view)
        assert len(controller.analyze_io_view.responses) == 3
        controller.app_view.set_current_tab(controller.analyze_speed_view)
        assert controller.analyze_speed_view.ui.stimulusComboBox.count() == 3
        controller.app_view.set_current_tab(controller.analyze_tetanus_view)
        assert len(controller.analyze_tetanus_view.peak_markers.points()) == 96
    finally:
        controller.app_view.close()
        app.processEvents()


def test_debug_snapshot_and_timestamp_only_change_on_manual_refresh(monkeypatch):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    debug = controller.debug_view
    refresh = next(
        button
        for button in debug.findChildren(QPushButton)
        if button.text() == "Refresh"
    )
    times = [
        datetime(2026, 11, 27, 12, 0, 1, 1000),
        datetime(2026, 11, 27, 12, 0, 2, 2000),
    ]
    clock = MagicMock()
    clock.now.side_effect = times
    monkeypatch.setattr("app.feature.debug.debug_view.datetime", clock)

    try:
        controller.app_view.ui.actionDebug.trigger()
        assert debug.debugTextEdit.toPlainText() == ""
        assert debug.last_refresh_label.text() == ""
        assert all(not button.isEnabled() for button in debug.section_buttons.values())

        refresh.click()
        snapshot = debug.debugTextEdit.toPlainText()
        debug.debugTextEdit.selectAll()
        selected_text = debug.debugTextEdit.textCursor().selectedText()
        assert selected_text.replace("\u2029", "\n") == snapshot
        timestamp = debug.last_refresh_label.text()
        assert timestamp == "Last refresh: 12:00:01"

        assert set(debug.section_buttons) == set(json.loads(snapshot))
        for section, button in debug.section_buttons.items():
            assert button.isEnabled()
            button.click()
            assert debug.searchLineEdit.text() == section
            assert (
                debug.debugTextEdit.textCursor()
                .block()
                .text()
                .startswith(f'  "{section}":')
            )
        assert debug.debugTextEdit.toPlainText() == snapshot
        assert debug.last_refresh_label.text() == timestamp

        controller.app_model.update_protocol_config(ProtocolConfig(2, 3, [5], 4))
        app.processEvents()
        assert debug.debugTextEdit.toPlainText() == snapshot
        assert debug.last_refresh_label.text() == timestamp

        debug.close()
        controller.app_view.ui.actionDebug.trigger()
        assert debug.debugTextEdit.toPlainText() == snapshot
        assert debug.last_refresh_label.text() == timestamp

        refresh.click()
        state = json.loads(debug.debugTextEdit.toPlainText())
        assert state["protocol_config"]["sample_rate_divider"] == 4
        assert debug.last_refresh_label.text() == "Last refresh: 12:00:02"
        assert clock.now.call_count == 2
    finally:
        debug.close()
        controller.app_view.close()
        app.processEvents()


def test_analysis_tabs_defer_redraw_until_selected(monkeypatch):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    views = (
        controller.analyze_io_view,
        controller.analyze_speed_view,
        controller.analyze_tetanus_view,
        controller.preview_view,
    )
    draws = [MagicMock() for view in views]
    for view, draw in zip(views, draws, strict=True):
        monkeypatch.setattr(view, "set_data", draw)

    try:
        data, payload = gen_dummy_recording(0.01, 3, 4)
        model.update_recording(data, payload["metadata"], payload["experiment_config"])
        filtered = data.copy()
        filtered["ai0_(V)"] *= 2
        model.update_filtered_data(filtered)
        assert all(draw.call_count == 0 for draw in draws)

        for view, draw in zip(views, draws, strict=True):
            controller.app_view.set_current_tab(view)
            assert draw.call_count == 1
            assert draw.call_args.args[0] is filtered

        # Only the active Preview tab draws immediately. Already clean tabs skip activation.
        controller.app_view.set_current_tab(views[0])
        assert draws[0].call_count == 1
        controller.app_view.set_current_tab(views[-1])
        model.clear_experiment_data()
        assert [draw.call_count for draw in draws] == [1, 1, 1, 2]
        draws[-1].assert_called_with(
            None, {}, {}, preserve_range=False, refit_amplitude=True
        )

        controller.app_view.set_current_tab(views[0])
        assert draws[0].call_count == 2
        draws[0].assert_called_with(
            None, {}, {}, preserve_range=False, refit_amplitude=True
        )
    finally:
        controller.app_view.close()
        app.processEvents()


def test_analysis_tabs_share_pin_and_stimulus_selections():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    window = controller.app_view
    io = controller.analyze_io_view
    speed = controller.analyze_speed_view
    preview = controller.preview_view
    tetanus = controller.analyze_tetanus_view
    preview_changes = QSignalSpy(preview.display_selection_changed)

    try:
        data, payload = gen_dummy_recording(0.02, 5, 4)
        controller.app_model.update_recording(
            data, payload["metadata"], payload["experiment_config"]
        )
        window.set_current_tab(speed)
        speed.pins_selector.setText("3, 5-6")
        speed.pins_selector.editingFinished.emit()
        speed.ui.stimulusComboBox.setCurrentIndex(2)

        assert preview.ui.pinsLineEdit.text() == "3, 5-6"
        assert preview.ui.stimuliLineEdit.text() == "3"
        assert preview_changes.count() == 0
        assert not preview.curves
        assert tetanus.pins_selector.text() == "3, 5-6"
        assert tetanus.stimuli_selector.text() == "3"
        assert not tetanus.curves
        window.set_current_tab(preview)
        assert preview._pin_selection.selected() == [3, 5, 6]
        assert preview._stimulus_selection.selected() == [3]

        preview.ui.pinsLineEdit.setText("6, 8")
        preview.ui.pinsLineEdit.editingFinished.emit()
        preview.ui.stimuliLineEdit.setText("2, 4")
        preview.ui.stimuliLineEdit.editingFinished.emit()
        window.set_current_tab(io)
        assert io.pin_selector.currentText().startswith("Pin 6:")
        assert io.stimuli_selector.text() == "2, 4"
        assert [response.number for response in io._displayed_responses] == [2, 4]
        window.set_current_tab(speed)
        assert speed.ui.stimulusComboBox.currentIndex() == 1
        assert [label.toPlainText() for label in speed.pin_labels] == ["Pin 6", "Pin 8"]

        window.set_current_tab(io)
        io.pin_selector.setCurrentIndex(7)
        io.stimuli_selector.setText("4")
        io.stimuli_selector.editingFinished.emit()
        io.stimuli_selector.setText("99")
        io.stimuli_selector.editingFinished.emit()
        window.set_current_tab(preview)
        assert preview._pin_selection.selected() == [8]
        assert preview._stimulus_selection.selected() == [4]
        assert preview_changes.count() == 2

        window.set_current_tab(tetanus)
        assert [label.toPlainText() for label in tetanus.pin_labels] == ["Pin 8"]
        tetanus.pins_selector.setText("2-3")
        tetanus.pins_selector.editingFinished.emit()
        tetanus.stimuli_selector.setText("1, 3")
        tetanus.stimuli_selector.editingFinished.emit()
        assert [label.toPlainText() for label in tetanus.pin_labels] == ["Pin 2", "Pin 3"]
        assert {marker.data()["number"] for marker in tetanus.peak_markers.points()} == {1, 3}
        assert preview.ui.pinsLineEdit.text() == "2-3"
        assert preview.ui.stimuliLineEdit.text() == "1, 3"
    finally:
        window.close()
        app.processEvents()


def test_preview_and_analysis_tabs_share_applicable_view_options():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    view = controller.app_view
    menu = view.ui.menuView
    tabs = view.ui.tabWidget
    preview = controller.preview_view
    views = (
        controller.analyze_io_view,
        controller.analyze_speed_view,
        controller.analyze_tetanus_view,
    )

    def visible_actions():
        return [
            action
            for action in menu.actions()
            if action.isVisible() and not action.isSeparator()
        ]

    try:
        assert [
            tabs.tabText(index) for index in range(tabs.count())
            if tabs.isTabVisible(index)
        ] == ["1. Stimulus", "2. Record", "3. Preview", "4a. IO", "4b. Speed", "4c. Tetanus"]
        assert visible_actions() == [view.ui.actionDebug]

        view.set_current_tab(preview)
        assert visible_actions() == [
            view.ui.actionDebug,
            preview.show_stimulus_onsets,
            preview.trace_clipping.action,
        ]
        for analysis_view in views:
            view.set_current_tab(analysis_view)
            options = analysis_view.display_options
            assert visible_actions() == [
                view.ui.actionDebug, *options.actions, analysis_view.trace_clipping.action
            ]
            assert all(action.isCheckable() for action in options.actions)
            assert options.detection_bounds.isChecked()

        data, payload = gen_dummy_recording(0.02, 3, 4)
        controller.app_model.update_recording(
            data, payload["metadata"], payload["experiment_config"]
        )
        view.set_current_tab(preview)
        onsets = tuple(preview.onset_lines)
        assert onsets

        tetanus = views[-1]
        view.set_current_tab(tetanus)
        for action in tetanus.display_options.actions:
            action.trigger()
            assert not action.isChecked()
        tetanus.trace_clipping.action.trigger()
        assert tetanus.trace_clipping.action.isChecked()
        assert tuple(preview.onset_lines) == onsets

        view.set_current_tab(preview)
        assert not preview.show_stimulus_onsets.isChecked()
        assert not preview.onset_lines
        assert preview.trace_clipping.action.isChecked()
        assert visible_actions() == [
            view.ui.actionDebug, preview.show_stimulus_onsets, preview.trace_clipping.action
        ]

        preview.show_stimulus_onsets.trigger()
        for analysis_view in views:
            view.set_current_tab(analysis_view)
            options = analysis_view.display_options
            assert options.stimulus_onsets.isChecked()
            assert not options.detection_bounds.isChecked()
            assert not options.minimum.isChecked()
            assert not options.maximum.isChecked()
            assert analysis_view.trace_clipping.action.isChecked()

        view.set_current_tab(controller.protocol_view)
        assert visible_actions() == [view.ui.actionDebug]
    finally:
        view.close()
        app.processEvents()


def test_analysis_filter_dropdowns_share_live_settings_and_defer_hidden_draws(
    monkeypatch,
):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    views = (
        controller.analyze_io_view,
        controller.analyze_speed_view,
        controller.analyze_tetanus_view,
        controller.preview_view,
    )
    editors = []
    for view in views:
        editor = view.findChild(FilterControls)
        assert editor is not None
        editors.append(editor)
    main_editor = controller.filter_view.filter_controls
    tabs = controller.app_view.ui.tabWidget
    filter_page = controller.filter_view.parentWidget()
    assert filter_page is not None
    filter_index = tabs.indexOf(filter_page)
    draws = [MagicMock() for _ in views]
    for view, draw in zip(views, draws, strict=True):
        monkeypatch.setattr(view, "set_data", draw)
    preview = MagicMock()
    monkeypatch.setattr(controller.filter_view, "show_preview", preview)

    try:
        assert filter_index >= 0
        assert not tabs.isTabVisible(filter_index)
        for view, editor in zip(views, editors, strict=True):
            sidebar = view.ui.leftLayout
            editor_item = sidebar.itemAt(sidebar.count() - 1)
            assert editor_item is not None and editor_item.widget() is editor

            toggle = editor.findChild(QToolButton)
            assert toggle is not None
            menu = toggle.menu()
            assert menu is not None
            action = menu.actions()[0]
            assert isinstance(action, QWidgetAction)
            assert action.defaultWidget().isAncestorOf(editor.cutoff)
            assert not menu.isVisible()
            assert not editor.smoothing_enabled.isEnabled()

        raw, payload = gen_dummy_recording(0.01, 3, 4)
        original = raw.copy()
        model.update_recording(raw, payload["metadata"], payload["experiment_config"])
        controller.app_view.set_current_tab(views[-1])
        preview_editor = editors[-1]
        assert not preview_editor.cutoff_slider.isEnabled()
        preview_editor.smoothing_enabled.setChecked(True)
        assert preview_editor.cutoff_slider.isEnabled()

        # Wait for an update while the active analysis slider is still held down.
        preview_editor.cutoff_slider.setSliderDown(True)
        update = QEventLoop()
        model.experiment_data_changed.connect(update.quit)
        preview_editor.cutoff_slider.setSliderPosition(160)
        QTimer.singleShot(3000, update.quit)
        update.exec()
        model.experiment_data_changed.disconnect(update.quit)

        assert preview_editor.cutoff_slider.isSliderDown()
        assert model.filtered_data_df is not None
        assert model.filtered_data_df is not raw
        assert not model.filtered_data_df.equals(raw)
        assert model.raw_data_df is not None
        pd.testing.assert_frame_equal(model.raw_data_df, original)
        assert all(
            editor.to_config() == model.filter_config
            for editor in [main_editor, *editors]
        )
        assert [draw.call_count for draw in draws] == [0, 0, 0, 2]
        assert draws[-1].call_args.args[0] is model.filtered_data_df
        preview.assert_not_called()
        preview_editor.cutoff_slider.setSliderDown(False)

        tabs.setTabVisible(filter_index, True)
        controller.app_view.set_current_tab(controller.filter_view)
        preview.assert_called_once()
        last_cutoff = model.filter_config.low_pass_cutoff_hz
        main_editor.smoothing_enabled.setChecked(False)
        main_editor.suppress_50hz.setChecked(False)
        main_editor.remove_dc.setChecked(False)
        controller.filter_controller.apply_filters(main_editor)
        assert model.filtered_data_df is not None
        pd.testing.assert_frame_equal(model.filtered_data_df, original)
        assert all(editor.to_config() == model.filter_config for editor in editors)
        assert all(not editor.smoothing_enabled.isChecked() for editor in editors)
        assert all(editor.cutoff.value() == last_cutoff for editor in editors)
        assert [draw.call_count for draw in draws] == [0, 0, 0, 2]

        controller.app_view.set_current_tab(views[0])
        draws[0].assert_called_once()
        assert draws[0].call_args.args[0] is model.filtered_data_df

        model.update_filter_config(FilterConfig(450, True, True))
        assert all(
            editor.to_config() == model.filter_config
            for editor in [main_editor, *editors]
        )
        assert [draw.call_count for draw in draws] == [1, 0, 0, 2]

        editors[0].cutoff.setValue(100_000)
        controller.filter_controller.apply_filters(editors[0])
        assert "Could not apply filters" in editors[0].status.text()
        assert main_editor.to_config() == model.filter_config

        model.clear_experiment_data()
        assert all(editor.to_config() == model.filter_config for editor in editors)
        assert all(not editor.smoothing_enabled.isEnabled() for editor in editors)

        editors[-1].auto_apply.setChecked(False)
        assert all(
            not editor.auto_apply.isChecked()
            and editor.cutoff_slider.hasTracking()
            and editor.gaussian_slider.hasTracking()
            for editor in [main_editor, *editors]
        )
    finally:
        controller.app_view.close()
        app.processEvents()


@pytest.mark.parametrize(
    "case",
    [
        "cancel",
        "invalid_json",
        "wrong_format",
        "wrong_count",
        "sidecar_count",
        "no_data",
    ],
)
def test_load_metadata_failure_preserves_recording(monkeypatch, tmp_path, case):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    data, payload = gen_dummy_recording(0.01, 3, 4)
    if case != "no_data":
        model.update_recording(data, payload["metadata"], payload["experiment_config"])
    csv_path = tmp_path / "recording.csv"
    filename = csv_path.with_suffix(".json")
    if case == "sidecar_count":
        data_io.write_data(csv_path, data)
    if case == "invalid_json":
        filename.write_text("invalid json")
    elif case == "wrong_format":
        data_io.write_metadata(filename, {"stim_config": {}})
    else:
        data_io.write_metadata(filename, {"metadata": {"sample_count": 999}})
    monkeypatch.setattr(
        data_dialog,
        "show_load_json_dialog",
        lambda: None if case == "cancel" else str(filename),
    )
    messages = []
    monkeypatch.setattr(
        QMessageBox, "exec", lambda dialog: messages.append(dialog.windowTitle())
    )
    previous_metadata = model.experiment_metadata
    previous_config = model.experiment_config
    previous_data = model.raw_data_df
    tabs = controller.app_view.ui.tabWidget
    previous_page = tabs.currentWidget()
    try:
        if case == "sidecar_count":
            controller.load_experiment_data(str(csv_path))
        else:
            controller.app_view.ui.actionLoad_metadata.trigger()
        assert model.experiment_metadata is previous_metadata
        assert model.experiment_config is previous_config
        assert model.raw_data_df is previous_data
        assert tabs.currentWidget() is previous_page
        expected = "Load data" if case == "sidecar_count" else "Load metadata"
        assert messages == ([] if case == "cancel" else [expected])
    finally:
        controller.app_view.close()
        app.processEvents()


@pytest.mark.parametrize(
    ("method", "chooser", "file_operation", "title", "filename"),
    [
        (
            "save_experiment_data",
            "show_save_dialog",
            "write_recording",
            "Save data",
            "test.csv",
        ),
        (
            "load_experiment_data",
            "show_load_dialog",
            "read_data",
            "Load data",
            "test.csv",
        ),
        (
            "save_recording_metadata",
            "show_save_json_dialog",
            "write_metadata",
            "Save metadata",
            "test.json",
        ),
        (
            "load_experiment_metadata",
            "show_load_json_dialog",
            "read_recording_metadata",
            "Load metadata",
            "test.json",
        ),
        (
            "save_stimulus_state",
            "show_save_json_dialog",
            "write_metadata",
            "Save stimulus",
            "test.stimulus.json",
        ),
        (
            "load_protocol_state",
            "show_load_json_dialog",
            "read_metadata",
            "Load protocol",
            "test.json",
        ),
    ],
)
def test_file_error_names_the_attempted_operation(
    monkeypatch, tmp_path, method, chooser, file_operation, title, filename
):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    controller.app_model.update_recording(pd.DataFrame({"pin1": [0.0]}), {}, {})
    chosen_path = tmp_path / ("test.csv" if filename.endswith(".csv") else "test.json")
    monkeypatch.setattr(data_dialog, chooser, lambda: str(chosen_path))
    monkeypatch.setattr(
        data_io, file_operation, lambda *args, **kwargs: "Permission denied."
    )

    messages = []
    monkeypatch.setattr(
        QMessageBox,
        "exec",
        lambda dialog: messages.append(
            (dialog.windowTitle(), dialog.text(), dialog.detailedText())
        ),
    )
    try:
        getattr(controller, method)()
        details = str(tmp_path / filename)
        if method == "save_experiment_data":
            details = f"Data (CSV)\n{details}\n\nMetadata (JSON)\n{tmp_path / 'test.json'}"
        assert messages == [
            (
                title,
                f"Could not {title.lower()}.\n\nPermission denied.",
                details,
            )
        ]
    finally:
        controller.app_view.close()
        app.processEvents()


def test_load_invalid_protocol_reports_the_operation_and_preserves_settings(
    monkeypatch, tmp_path
):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    previous = model.export_state()
    filename = tmp_path / "test.protocol.json"
    data_io.write_metadata(
        filename,
        {
            "protocol_config": previous["protocol_config"] | {"sample_rate_divider": 2},
            "filter_config": [],
        },
    )
    monkeypatch.setattr(data_dialog, "show_load_json_dialog", lambda: str(filename))
    messages = []
    monkeypatch.setattr(
        QMessageBox, "exec", lambda dialog: messages.append(dialog.windowTitle())
    )
    try:
        controller.load_protocol_state()
        assert messages == ["Load protocol"]
        assert model.export_state() == previous
    finally:
        controller.app_view.close()
        app.processEvents()


@pytest.mark.parametrize("error", [None, RuntimeError("Device disconnected")])
def test_record_button_runs_protocol_and_reports_errors(monkeypatch, error):
    app = QApplication.instance() or QApplication([])
    messages = []
    monkeypatch.setattr(
        QMessageBox, "exec", lambda dialog: messages.append(dialog.text())
    )
    controller = AppController()
    controller.nidaq_controller.run = MagicMock(side_effect=error)
    try:
        controller.protocol_view.ui.pushButton.click()
        controller.nidaq_controller.run.assert_called_once_with()
        assert messages == ([] if error is None else [f"Recording failed: {error}"])
        assert controller.protocol_view.ui.actualSampleRateLabel.text() == "17.8571 kHz"
    finally:
        controller.app_view.close()
        app.processEvents()


def test_recording_csv_json_round_trip_preserves_recorded_settings(
    monkeypatch, tmp_path
):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    filename = str(tmp_path / "recording.csv")
    save_picker = MagicMock(return_value=filename)
    load_picker = MagicMock(return_value=filename)
    monkeypatch.setattr(data_dialog, "show_save_dialog", save_picker)
    monkeypatch.setattr(data_dialog, "show_load_dialog", load_picker)
    monkeypatch.setattr("app.app_controller.getpass.getuser", lambda: "student")
    messages = []
    monkeypatch.setattr(
        QMessageBox, "exec", lambda dialog: messages.append((dialog.windowTitle(), dialog.text()))
    )
    data = pd.DataFrame(
        {
            "t_(s)": [0.0, 0.001, 0.002, 0.003],
            "ai0_(V)": [0.1, 0.2, 0.3, 0.4],
            "ai1_(V)": [-0.1, -0.2, -0.3, -0.4],
        }
    )
    metadata = {
        "recording_timestamp": "2026-12-05T13:14:15+01:00",
        "sample_rate_hz": 1000.0,
        "stimulus_size_samples": 2,
        "stimulus_count": 2,
        "sample_count": 4,
        "pin_channels": {"ai0_(V)": 1, "ai1_(V)": 2},
        "lab_notes": {"trial": "example"},
    }
    config = {
        "stim_config": StimulusConfig(0.002, 3.0, [], n_steps=2).to_dict(),
        "protocol_config": {
            "positive_channel": 0,
            "negative_channel": 1,
            "selected_pins": [3],
            "sample_rate_divider": 1,
        },
    }
    observed_metadata = []
    controller.app_model.experiment_data_changed.connect(
        lambda: observed_metadata.append(dict(controller.app_model.experiment_metadata))
    )
    try:
        controller.app_model.update_recording(data, metadata, config)
        assert observed_metadata == [metadata]
        preview = controller.preview_view
        preview.set_sample_rate_si(True)
        controller.app_view.set_current_tab(preview)
        metadata_editor = preview.ui.recordingMetadataTextEdit
        metadata_title = preview.ui.title_recording_metadata
        assert metadata_title.text() == "Recording metadata"
        assert not metadata_title.isHidden()
        assert "Total duration · 0.004 s" in metadata_editor.toPlainText()
        assert "Recording metadata" not in metadata_editor.toPlainText()

        # Changing controls must not change the settings saved with the recording.
        controller.app_model.update_stim_config(StimulusConfig(0.1, 3.0, [], n_steps=5))
        controller.save_experiment_data()
        save_picker.assert_called_once()
        locations = f"Data (CSV)\n{filename}\n\nMetadata (JSON)\n{tmp_path / 'recording.json'}"
        assert messages == [("Recording saved", locations)]
        saved = data_io.read_metadata(tmp_path / "recording.json")
        assert isinstance(saved, dict), saved
        assert set(saved) == {"metadata", "experiment_config", "stim_config"}
        assert saved["stim_config"] == config["stim_config"]
        assert saved["experiment_config"] == config
        for key, value in metadata.items():
            assert saved["metadata"][key] == value
        assert saved["metadata"]["file"] == "recording.csv"
        assert saved["metadata"]["metadata_file"] == "recording.json"
        assert saved["metadata"]["recording_duration_s"] == pytest.approx(0.004)
        assert saved["metadata"]["save_user"] == "student"
        assert metadata_editor.isReadOnly()
        assert "Metadata file · recording.json" in metadata_editor.toPlainText()
        controller.app_model.clear_experiment_data()
        assert metadata_editor.isHidden()
        assert metadata_title.isHidden()

        # A paired JSON file can predate the embedded filename field.
        legacy_metadata = saved["metadata"].copy()
        del legacy_metadata["metadata_file"]
        assert not data_io.write_metadata(
            tmp_path / "recording.json", saved | {"metadata": legacy_metadata}
        )
        controller.app_view.set_current_tab(controller.stimulus_view)
        controller.app_view.ui.actionLoad_data.trigger()
        load_picker.assert_called_once()
        assert messages == [("Recording saved", locations)]
        assert controller.app_view.ui.tabWidget.currentWidget() is preview.parentWidget()
        assert controller.app_model.raw_data_df is not None
        pd.testing.assert_frame_equal(controller.app_model.raw_data_df, data)
        assert controller.app_model.experiment_metadata == saved["metadata"]
        assert controller.app_model.experiment_config == config
        assert controller.app_model.stim_config.n_steps == 5
        assert len(preview.curves) == 2
        x, y = preview.curves[0].getOriginalDataset()
        np.testing.assert_array_equal(x, data["t_(s)"])
        np.testing.assert_array_equal(y, data["ai0_(V)"])
        preview_text = metadata_editor.toPlainText()
        assert metadata["recording_timestamp"] in preview_text
        assert "File · recording.csv" in preview_text
        assert "Metadata file · recording.json" in preview_text
        assert "Sample rate · 1 kHz\nTotal duration · 0.004 s" in preview_text
        assert 'Pin channels · {"ai0_(V)": 1, "ai1_(V)": 2}' in preview_text
        assert "Samples per stimulus · 2" in preview_text
        assert 'lab_notes · {"trial": "example"}' in preview_text
        assert "Saved by · student" in preview_text
        assert f'Save date · {saved["metadata"]["save_date"]}' in preview_text
        assert f'Save time · {saved["metadata"]["save_time"]}' in preview_text
    finally:
        controller.app_view.close()
        app.processEvents()


@pytest.mark.parametrize("use_picker", [True, False])
def test_load_csv_without_json_clears_previous_recording_metadata(
    monkeypatch, tmp_path, use_picker
):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    filename = tmp_path / "legacy.csv"
    data = pd.DataFrame({"t_(s)": [0.0, 0.001], "ai0_(V)": [0.1, 0.2]})
    data_io.write_data(filename, data)
    load_picker = MagicMock(return_value=str(filename))
    monkeypatch.setattr(data_dialog, "show_load_dialog", load_picker)
    saved_path = tmp_path / "resaved.csv"
    monkeypatch.setattr(data_dialog, "show_save_dialog", lambda: str(saved_path))
    messages = []
    monkeypatch.setattr(QMessageBox, "exec", lambda dialog: messages.append(dialog.text()))
    controller.app_model.experiment_metadata = {"stimulus_count": 10}
    controller.app_model.experiment_config = {"stim_config": {"n_steps": 10}}
    try:
        if use_picker:
            controller.app_view.ui.actionLoad_data.trigger()
            load_picker.assert_called_once()
        else:
            controller.load_experiment_data(str(filename))
            load_picker.assert_not_called()
        assert controller.app_model.raw_data_df is not None
        pd.testing.assert_frame_equal(controller.app_model.raw_data_df, data)
        assert controller.app_model.experiment_metadata == {}
        assert controller.app_model.experiment_config == {}
        assert not messages

        preview = controller.preview_view
        assert controller.app_view.ui.tabWidget.currentWidget() is preview.parentWidget()
        editor = preview.ui.recordingMetadataTextEdit
        assert editor.toPlainText() == "Metadata file · No JSON file attached"

        controller.save_experiment_data()
        saved = data_io.read_metadata(saved_path.with_suffix(".json"))
        assert isinstance(saved, dict)
        assert saved["metadata"]["sample_rate_hz"] == pytest.approx(1000)
        assert saved["metadata"]["recording_duration_s"] == pytest.approx(0.002)
        assert saved["metadata"]["recording_timestamp"] is None
        assert "stim_config" not in saved
        assert "Metadata file · resaved.json" in editor.toPlainText()
    finally:
        controller.app_view.close()
        app.processEvents()


def test_app_starts_on_stimulus_tab():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    try:
        controller.start()
        tabs = controller.app_view.ui.tabWidget
        assert tabs.currentIndex() == 0
        assert tabs.currentWidget() is controller.stimulus_view.parentWidget()
    finally:
        controller.app_view.close()
        app.processEvents()


@pytest.mark.parametrize("confirm", [False, True])
def test_new_experiment_requires_confirmation(monkeypatch, confirm):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    model.update_stim_config(StimulusConfig(0.1, 1.5, [], n_steps=2))
    model.update_protocol_config(ProtocolConfig(2, 3, [5], 4))
    model.update_filter_config(FilterConfig(250.0, False, False))
    data = pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [0.1, 0.2]})
    model.update_raw_data(data)
    model.experiment_metadata = {"run": 3}
    original_state = model.export_state()
    tabs = controller.app_view.ui.tabWidget
    controller.app_view.set_current_tab(controller.protocol_view)
    original_tab = tabs.currentWidget()
    dialogs = []

    def answer(dialog):
        dialogs.append(dialog)
        assert model.export_state() == original_state
        assert model.raw_data_df is data
        assert tabs.currentWidget() is original_tab
        assert dialog.defaultButton() == dialog.button(
            QMessageBox.StandardButton.Cancel
        )
        return (
            QMessageBox.StandardButton.Yes
            if confirm
            else QMessageBox.StandardButton.Cancel
        )

    monkeypatch.setattr(QMessageBox, "exec", answer)
    try:
        controller.app_view.ui.actionNew.trigger()
        assert len(dialogs) == 1
        if confirm:
            assert tabs.currentWidget() is controller.stimulus_view.parentWidget()
            assert model.stim_config == DEFAULT_STIMULUS_CONFIG
            assert model.protocol_config == DEFAULT_PROTOCOL_CONFIG
            assert model.filter_config == DEFAULT_FILTER_CONFIG
            assert model.raw_data_df is None
            assert model.filtered_data_df is None
            assert model.experiment_metadata == {}
        else:
            assert tabs.currentWidget() is original_tab
            assert model.export_state() == original_state
            assert model.raw_data_df is data
            assert model.experiment_metadata == {"run": 3}
    finally:
        controller.app_view.close()
        app.processEvents()


@pytest.mark.parametrize(
    "action_name", ["actionReset_stimulus", "actionReset_protocol", "actionClear_data"]
)
def test_cancel_edit_action_preserves_state(monkeypatch, action_name):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    model.update_stim_config(StimulusConfig(0.1, 1.5, [], n_steps=2))
    model.update_protocol_config(ProtocolConfig(2, 3, [5], 4))
    model.update_filter_config(FilterConfig(250.0, False, False))
    data = pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [0.1, 0.2]})
    model.update_raw_data(data)
    model.experiment_metadata = {"run": 3}
    original_state = model.export_state()
    dialogs = []

    def cancel(dialog):
        dialogs.append(dialog.icon())
        assert model.export_state() == original_state
        assert model.raw_data_df is data
        assert dialog.defaultButton() == dialog.button(
            QMessageBox.StandardButton.Cancel
        )
        return QMessageBox.StandardButton.Cancel

    monkeypatch.setattr(QMessageBox, "exec", cancel)
    try:
        getattr(controller.app_view.ui, action_name).trigger()
        assert dialogs == [QMessageBox.Icon.Question]
        assert model.export_state() == original_state
        assert model.raw_data_df is data
        assert model.filtered_data_df is data
        assert model.experiment_metadata == {"run": 3}
    finally:
        controller.app_view.close()
        app.processEvents()


def test_clear_data_preserves_settings(reset_messages):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    model.update_raw_data(pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [0.1, 0.2]}))
    model.experiment_metadata = {"run": 3}
    model.experiment_config = {"name": "recording"}
    state = model.export_state()
    try:
        controller.app_view.ui.actionClear_data.trigger()
        assert model.raw_data_df is None
        assert model.filtered_data_df is None
        assert model.experiment_metadata == {}
        assert model.experiment_config == {}
        assert model.export_state() == state
        assert controller.analyze_io_view.curve.getData() == (None, None)
        assert reset_messages == [("Clear complete", "Data has been cleared.")]
    finally:
        controller.app_view.close()
        app.processEvents()


def test_load_data_action_is_connected(monkeypatch):
    app = QApplication.instance() or QApplication([])
    load_requests = []

    monkeypatch.setattr(
        AppController,
        "load_experiment_data",
        lambda self: load_requests.append(True),
    )

    controller = AppController()
    controller.app_view.ui.actionLoad_data.trigger()
    app.processEvents()

    assert load_requests == [True]
    controller.app_view.close()
    app.processEvents()


def test_load_protocol_action_is_connected(monkeypatch):
    app = QApplication.instance() or QApplication([])
    load_requests = []

    monkeypatch.setattr(
        AppController,
        "load_protocol_state",
        lambda self: load_requests.append(True),
    )

    controller = AppController()
    controller.app_view.ui.actionLoad_protocol.trigger()
    app.processEvents()

    assert load_requests == [True]
    controller.app_view.close()
    app.processEvents()


def test_state_filename_uses_typed_json_suffix():
    app = QApplication.instance() or QApplication([])
    controller = AppController()

    assert controller._state_filename("test.json", "stimulus").endswith(
        "test.stimulus.json"
    )
    assert controller._state_filename("test.protocol.json", "filter").endswith(
        "test.filter.json"
    )

    controller.app_view.close()
    app.processEvents()


def test_save_stimulus_state_writes_typed_json(monkeypatch):
    app = QApplication.instance() or QApplication([])
    writes = []

    monkeypatch.setattr(data_dialog, "show_save_json_dialog", lambda: "test.json")
    monkeypatch.setattr(
        data_io,
        "write_metadata",
        lambda filename, state: writes.append((filename, state)),
    )

    controller = AppController()
    controller.save_stimulus_state()

    assert writes[0][0].endswith("test.stimulus.json")
    assert set(writes[0][1]) == {"stim_config"}

    controller.app_view.close()
    app.processEvents()


def test_save_protocol_action_is_connected(monkeypatch):
    app = QApplication.instance() or QApplication([])
    save_requests = []

    monkeypatch.setattr(
        AppController,
        "save_protocol_state",
        lambda self: save_requests.append("protocol"),
    )

    controller = AppController()
    controller.app_view.ui.actionSave_protocol.trigger()
    app.processEvents()

    assert save_requests == ["protocol"]
    controller.app_view.close()
    app.processEvents()


def test_save_protocol_and_filter_state_write_typed_json(monkeypatch):
    app = QApplication.instance() or QApplication([])
    filenames = iter(["test.json", "test.json"])
    writes = []

    monkeypatch.setattr(data_dialog, "show_save_json_dialog", lambda: next(filenames))
    monkeypatch.setattr(
        data_io,
        "write_metadata",
        lambda filename, state: writes.append((filename, state)),
    )

    controller = AppController()
    controller.save_protocol_state()

    assert writes[0][0].endswith("test.protocol.json")
    assert set(writes[0][1]) == {"protocol_config", "filter_config"}
    assert len(writes) == 1

    controller.app_view.close()
    app.processEvents()


@pytest.mark.parametrize(
    "file_kind", ["combined", "older_combined", "legacy", "unwrapped", "draft"]
)
def test_load_protocol_restores_settings(monkeypatch, file_kind):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    state = controller.app_model.export_state()
    state["protocol_config"]["sample_rate_divider"] = 8
    state["filter_config"]["low_pass_cutoff_hz"] = 250.0
    state["filter_config"]["suppress_50hz"] = True
    state["filter_config"]["remove_dc_offset"] = True
    state["filter_config"]["gaussian_sigma_ms"] = 0.025
    expected_filter = controller.app_model.filter_config
    if file_kind in ("combined", "older_combined", "draft"):
        if file_kind == "older_combined":
            state["filter_config"].pop("gaussian_sigma_ms")
        if file_kind == "draft":
            state["protocol_config"]["positive_channel"] = [0, 4]
            state["protocol_config"]["negative_channel"] = []
            state["protocol_config"]["selected_pins"].remove(5)
        payload = {key: state[key] for key in ("protocol_config", "filter_config")}
        expected_filter = FilterConfig(**state["filter_config"])
    elif file_kind == "legacy":
        payload = {"protocol_config": state["protocol_config"]}
    else:
        payload = state["protocol_config"]

    monkeypatch.setattr(
        data_dialog, "show_load_json_dialog", lambda: "test.protocol.json"
    )
    monkeypatch.setattr(data_io, "read_metadata", lambda filename: payload)
    try:
        controller.app_view.ui.actionLoad_protocol.trigger()
        assert controller.app_model.protocol_config.sample_rate_divider == 8
        assert controller.protocol_view.ui.sampleRateDividerComboBox.currentData() == 8
        assert controller.app_model.filter_config == expected_filter
        assert controller.filter_view.filter_controls.to_config() == expected_filter
        assert (
            controller.app_model.export_state()["protocol_config"]
            == state["protocol_config"]
        )
        assert controller.protocol_view.ui.pushButton.isEnabled() == (
            file_kind != "draft"
        )
    finally:
        controller.app_view.close()
        app.processEvents()


def test_reset_config_actions_are_connected(monkeypatch):
    app = QApplication.instance() or QApplication([])
    reset_requests = []

    monkeypatch.setattr(
        AppController,
        "reset_stimulus_state",
        lambda self: reset_requests.append("stimulus"),
    )
    monkeypatch.setattr(
        AppController,
        "reset_protocol_state",
        lambda self: reset_requests.append("protocol"),
    )

    controller = AppController()
    controller.app_view.ui.actionReset_stimulus.trigger()
    controller.app_view.ui.actionReset_protocol.trigger()
    app.processEvents()

    assert reset_requests == ["stimulus", "protocol"]
    controller.app_view.close()
    app.processEvents()


@pytest.fixture
def reset_messages(monkeypatch):
    """Capture reset confirmations without blocking tests on a modal dialog."""
    messages = []

    def record_message(dialog):
        if dialog.icon() == QMessageBox.Icon.Question:
            return QMessageBox.StandardButton.Yes
        messages.append((dialog.windowTitle(), dialog.text()))
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr(QMessageBox, "exec", record_message)
    return messages


def test_reset_config_actions_restore_default_configs(reset_messages):
    app = QApplication.instance() or QApplication([])
    controller = AppController()

    controller.app_model.update_stim_config(
        StimulusConfig(
            dur_s=0.1,
            limit_v=0.5,
            n_steps=1,
            pulses=[Pulse(amp_v=0.2, start_s=0.001, dur_s=0.001)],
        )
    )
    controller.app_model.update_protocol_config(
        ProtocolConfig(
            positive_channel=4,
            negative_channel=5,
            selected_pins=[6, 7],
            sample_rate_divider=2,
        )
    )
    controller.app_model.update_filter_config(
        FilterConfig(
            low_pass_cutoff_hz=250.0,
            suppress_50hz=True,
            remove_dc_offset=True,
        )
    )

    controller.app_view.ui.actionReset_stimulus.trigger()
    controller.app_view.ui.actionReset_protocol.trigger()
    app.processEvents()

    assert reset_messages == [
        ("Reset complete", "Stimulus has been reset."),
        ("Reset complete", "Protocol has been reset."),
    ]
    assert controller.app_model.stim_config == DEFAULT_STIMULUS_CONFIG
    assert controller.app_model.stim_config is not DEFAULT_STIMULUS_CONFIG
    assert controller.app_model.protocol_config == DEFAULT_PROTOCOL_CONFIG
    assert controller.app_model.protocol_config is not DEFAULT_PROTOCOL_CONFIG
    assert controller.app_model.filter_config == DEFAULT_FILTER_CONFIG
    assert controller.app_model.filter_config is not DEFAULT_FILTER_CONFIG
    controller.filter_view.filter_controls.cutoff.setValue(123.0)
    assert controller.app_model.filter_config == DEFAULT_FILTER_CONFIG
    controller.filter_controller.update_ui_from_model()
    protocol_view_config = controller.protocol_view.to_config()
    assert (
        protocol_view_config.positive_channel
        == DEFAULT_PROTOCOL_CONFIG.positive_channel
    )
    assert (
        protocol_view_config.negative_channel
        == DEFAULT_PROTOCOL_CONFIG.negative_channel
    )
    assert [
        index
        for index, button in enumerate(controller.protocol_view.pinButtons, start=1)
        if button.pin_state == PinStateButton.GREEN_STATE
    ] == DEFAULT_PROTOCOL_CONFIG.selected_pins
    assert (
        controller.protocol_view.ui.sampleRateDividerComboBox.currentData()
        == DEFAULT_PROTOCOL_CONFIG.sample_rate_divider
    )
    assert not controller.filter_view.filter_controls.smoothing_enabled.isChecked()
    assert (
        controller.filter_view.filter_controls.suppress_50hz.isChecked()
        == DEFAULT_FILTER_CONFIG.suppress_50hz
    )
    assert (
        controller.filter_view.filter_controls.remove_dc.isChecked()
        == DEFAULT_FILTER_CONFIG.remove_dc_offset
    )

    controller.app_view.close()
    app.processEvents()


def test_reset_config_actions_restore_ui_after_ui_edits(reset_messages):
    app = QApplication.instance() or QApplication([])
    controller = AppController()

    controller.protocol_view.pinButtons[0].setChecked(True)
    controller.protocol_view.pinButtons[-1].setChecked(False)
    controller.protocol_view.ui.sampleRateDividerComboBox.setCurrentIndex(2)
    controller.filter_view.filter_controls.smoothing_enabled.setChecked(True)
    controller.filter_view.filter_controls.cutoff.setValue(123.0)
    controller.filter_view.filter_controls.suppress_50hz.setChecked(True)
    controller.filter_view.filter_controls.remove_dc.setChecked(True)
    app.processEvents()

    controller.app_view.ui.actionReset_protocol.trigger()
    app.processEvents()

    protocol_view_config = controller.protocol_view.to_config()
    assert (
        protocol_view_config.positive_channel
        == DEFAULT_PROTOCOL_CONFIG.positive_channel
    )
    assert (
        protocol_view_config.negative_channel
        == DEFAULT_PROTOCOL_CONFIG.negative_channel
    )
    assert [
        index
        for index, button in enumerate(controller.protocol_view.pinButtons, start=1)
        if button.pin_state == PinStateButton.GREEN_STATE
    ] == DEFAULT_PROTOCOL_CONFIG.selected_pins
    assert (
        controller.protocol_view.ui.sampleRateDividerComboBox.currentData()
        == DEFAULT_PROTOCOL_CONFIG.sample_rate_divider
    )
    assert not controller.filter_view.filter_controls.smoothing_enabled.isChecked()
    assert (
        controller.filter_view.filter_controls.suppress_50hz.isChecked()
        == DEFAULT_FILTER_CONFIG.suppress_50hz
    )
    assert (
        controller.filter_view.filter_controls.remove_dc.isChecked()
        == DEFAULT_FILTER_CONFIG.remove_dc_offset
    )

    controller.app_view.close()
    app.processEvents()


def test_reset_protocol_restores_pins_after_bulk_pin_edit(reset_messages):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    deselect_all_button = controller.protocol_view.findChild(
        QPushButton, "deselectAllPinsButton"
    )

    assert deselect_all_button is not None
    deselect_all_button.click()
    app.processEvents()

    assert controller.app_model.protocol_config.selected_pins == []

    controller.app_view.ui.actionReset_protocol.trigger()
    app.processEvents()

    assert [
        index
        for index, button in enumerate(controller.protocol_view.pinButtons, start=1)
        if button.pin_state == PinStateButton.GREEN_STATE
    ] == DEFAULT_PROTOCOL_CONFIG.selected_pins

    controller.app_view.close()
    app.processEvents()


class FakeSettings:
    def __init__(self, stored_font_size=10):
        self.stored_font_size = stored_font_size
        self.values = {}

    def value(self, key, default=None, type=None):
        if key == "ui/font_size":
            return self.stored_font_size

        return self.values.get(key, default)

    def setValue(self, key, value):
        self.values[key] = value


def test_sample_rate_si_preference_defaults_on_and_reformats_existing_labels(monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = FakeSettings()
    monkeypatch.setattr("app.app_controller.create_app_settings", lambda: settings)
    controller = AppController()

    try:
        controller.app_model.update_protocol_config(ProtocolConfig(0, 1, [3, 5, 7, 9], 4))
        checkbox = controller.preferences_view.sample_rate_si_checkbox
        view = controller.protocol_view
        assert checkbox.isChecked()
        assert view.ui.maxSampleRateLabel.text() == "62.5 kHz"
        assert view.ui.actualSampleRateLabel.text() == "15.625 kHz"

        checkbox.setChecked(False)
        assert settings.values["ui/sample_rate_si"] is False
        assert view.ui.maxSampleRateLabel.text() == "62500 Hz"
        assert view.ui.actualSampleRateLabel.text() == "15625 Hz"
        assert view.actual_sample_rate_hz == 15625

        controller.preferences_view.set_sample_rate_si(True)
        controller.restore_preferences()
        assert not checkbox.isChecked()
        assert view.ui.actualSampleRateLabel.text() == "15625 Hz"
    finally:
        controller.app_view.close()
        app.processEvents()


def test_hardware_preferences_apply_to_stimulus_and_speed(monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = FakeSettings()
    monkeypatch.setattr("app.app_controller.create_app_settings", lambda: settings)
    controller = AppController()

    try:
        preferences = controller.preferences_view
        stimulus = controller.stimulus_view
        model = controller.app_model
        spacing = controller.analyze_speed_view.ui.pinSpacingLabel
        assert preferences.pin_spacing_spin.value() == 3.0
        assert preferences.stimulus_voltage_limit_spin.value() == 1.5
        assert spacing.text() == "Adjacent pin spacing: 3 mm"

        preferences.pin_spacing_spin.setValue(4.5)
        preferences.stimulus_voltage_limit_spin.setValue(1.0)
        assert settings.values["hardware/pin_spacing_mm"] == 4.5
        assert settings.values["hardware/stimulus_voltage_limit_v"] == 1.0
        assert spacing.text() == "Adjacent pin spacing: 4.5 mm"
        assert stimulus.plotWidget.viewRange()[1] == pytest.approx([-1.05, 1.05])
        assert model.stim_config.limit_v == 1.0
        assert model.stim_config.stim.pulses[0].amp_v == 1.5
        samples, _ = model.stim_generator.sample_all(10_000)
        assert samples.max() == 1.0
        assert samples.min() == -1.0

        settings.values.update({
            "hardware/pin_spacing_mm": 4.0,
            "hardware/stimulus_voltage_limit_v": 2.5,
        })
        controller.restore_preferences()
        assert preferences.pin_spacing_spin.value() == 4.0
        assert preferences.stimulus_voltage_limit_spin.value() == 2.5
        assert spacing.text() == "Adjacent pin spacing: 4 mm"
        assert model.stim_config.limit_v == 2.5
        assert stimulus.plotWidget.viewRange()[1] == pytest.approx([-2.625, 2.625])
    finally:
        controller.app_view.close()
        app.processEvents()


def test_plot_theme_defaults_to_light_and_applies_to_open_plots(monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = FakeSettings()
    monkeypatch.setattr("app.app_controller.create_app_settings", lambda: settings)
    controller = AppController()
    try:
        controller.app_view.set_current_tab(controller.protocol_view)
        combo = controller.preferences_view.plot_theme_combo
        record_plot = controller.protocol_view.sampled_stimulus_plot
        assert combo.currentText() == "Light"
        assert record_plot.backgroundBrush().color().name() == "#ffffff"
        time_range = record_plot.viewRange()[0]

        combo.setCurrentText("Dark")
        assert settings.values["ui/dark_plots"] is True
        assert record_plot.backgroundBrush().color().name() == "#000000"
        assert controller.preview_view.plot_widget.backgroundBrush().color().name() == "#000000"
        assert record_plot.getAxis("left").textPen().color().lightness() > 0
        traces = record_plot.listDataItems()
        assert traces
        assert all(
            trace.opts["pen"].color().lightness() > 0
            and trace.opts["pen"].color().alpha() == 255
            for trace in traces
        )
        assert record_plot.viewRange()[0] == time_range

        controller.preferences_view.set_dark_plots(False)
        controller.restore_preferences()
        assert combo.currentText() == "Dark"
        combo.setCurrentText("Light")
        assert settings.values["ui/dark_plots"] is False
        assert record_plot.backgroundBrush().color().name() == "#ffffff"
    finally:
        controller.app_view.close()
        app.processEvents()


def test_restore_preferences_updates_font_size_spinbox_and_app_font(monkeypatch):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    monkeypatch.setattr(controller, "settings", FakeSettings(stored_font_size=13))

    controller.restore_preferences()

    assert controller.preferences_view.font_size() == 13
    assert QApplication.font().pointSize() == 13
    assert controller.app_view.ui.tabWidget.tabBar().font().pointSize() == 13
    debug_font = controller.debug_view.debugTextEdit.fontInfo()
    assert debug_font.family() == "Cascadia Mono"
    assert debug_font.pointSize() == 13
    assert (
        controller.stimulus_view.ui.title_stimulus.font().pointSize()
        == 13 + TITLE_LABEL_POINT_SIZE_INCREASE
    )

    controller.app_view.close()
    app.processEvents()


def test_preferences_font_size_spinbox_applies_and_persists_size(monkeypatch):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    fake_settings = FakeSettings()
    monkeypatch.setattr(controller, "settings", fake_settings)
    controller.preferences_view.set_font_size(10)

    controller.preferences_view.ui.fontSizeSpinBox.stepUp()
    app.processEvents()

    assert controller.preferences_view.font_size() == 11
    assert QApplication.font().pointSize() == 11
    assert controller.app_view.ui.tabWidget.tabBar().font().pointSize() == 11
    assert controller.debug_view.debugTextEdit.font().pointSize() == 11
    assert (
        controller.protocol_view.ui.title_controls.font().pointSize()
        == 11 + TITLE_LABEL_POINT_SIZE_INCREASE
    )
    assert fake_settings.values["ui/font_size"] == 11

    controller.preferences_view.ui.fontSizeSpinBox.stepDown()
    app.processEvents()

    assert controller.preferences_view.font_size() == 10
    assert QApplication.font().pointSize() == 10
    assert controller.app_view.ui.tabWidget.tabBar().font().pointSize() == 10
    assert controller.debug_view.debugTextEdit.font().pointSize() == 10
    assert (
        controller.protocol_view.ui.title_controls.font().pointSize()
        == 10 + TITLE_LABEL_POINT_SIZE_INCREASE
    )
    assert fake_settings.values["ui/font_size"] == 10

    controller.app_view.close()
    app.processEvents()
