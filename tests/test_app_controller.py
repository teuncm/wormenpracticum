import json
import os
from datetime import datetime
from unittest.mock import MagicMock
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import itertools

import numpy as np
import pandas as pd
import pytest
from PySide6.QtCore import QEvent, QEventLoop, Qt, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QApplication,
    QMessageBox,
    QPushButton,
)

from app.app_controller import AppController
from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.analysis.hover_cursor import HoverCursor
from app.feature.filter.filter_config import FilterConfig
from app.feature.filter.filter_controls import FilterControls
from app.feature.filter.filters import filter_recording
from app.feature.nidaq.capture_plan import DeviceLimits
from app.feature.stimulus.pulse import Pulse
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.shared import data_dialog, data_io
from app.shared.background import run_in_background
from app.shared.constants import (
    DEFAULT_FILTER_CONFIG,
    DEFAULT_PROTOCOL_CONFIG,
    DEFAULT_STIMULUS_CONFIG,
    TITLE_LABEL_POINT_SIZE_INCREASE,
)
from app.shared.recorded_setup import RecordedSetup
from tests.settings_helpers import import_settings
from tools.worm_recording_gen import gen_dummy_recording


def test_design_shortcuts_work_in_spinboxes_and_are_scoped_to_design():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    window = controller.app_view
    try:
        window.show()
        field = controller.stimulus_view.ui.nSpinBox
        field.setFocus()
        app.processEvents()
        designer = controller.stimulus_view
        assert not designer.findChild(QPushButton, "undo_button")
        assert not designer.findChild(QPushButton, "redo_button")
        assert not any(a.text() in ("Undo", "Redo") for a in window.ui.menuEdit.actions())

        undo = QKeySequence(QKeySequence.StandardKey.Undo)
        redo = QKeySequence(QKeySequence.StandardKey.Redo)
        original = field.value()
        field.setValue(original + 1)
        QTest.keySequence(field, undo)
        assert field.value() == original
        QTest.keySequence(field, redo)
        assert field.value() == original + 1

        # The shortcuts also work outside spinboxes, only while Design is visible.
        designer.stimulus_cards.setFocus()
        QTest.keySequence(designer.stimulus_cards, undo)
        assert field.value() == original
        window.set_current_tab(controller.preview_view)
        app.processEvents()
        QTest.keySequence(window, redo)
        assert field.value() == original
        window.set_current_tab(designer)
        app.processEvents()
        QTest.keySequence(designer.stimulus_cards, redo)
        assert field.value() == original + 1
    finally:
        window.deleteLater()
        app.processEvents()


def test_closing_main_window_destroys_owned_windows(monkeypatch):
    monkeypatch.setattr("app.feature.nidaq.device_polling.System.local", lambda: MagicMock(devices=[]))
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    windows = (
        controller.app_view,
        controller.about_view,
        controller.filter_view,
        controller.debug_view,
        controller.preferences_view,
    )
    destroyed = [QSignalSpy(window.destroyed) for window in windows]

    controller.start()
    controller.show_debug_view()
    controller.debug_view.close()
    controller.show_debug_view()
    assert controller.debug_view.isVisible()

    # Ownership keeps these windows above the main window without pinning them globally.
    for window in (controller.debug_view, controller.filter_view):
        assert window.isWindow() and window.parentWidget() is controller.app_view
        assert not window.windowFlags() & Qt.WindowType.WindowStaysOnTopHint

    controller.app_view.close()
    # Tests outside app.exec() need to deliver the close-triggered deletion explicitly.
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    assert all(spy.count() == 1 for spy in destroyed)


def test_recording_preserves_raw_samples_and_restores_filtered_analysis(
    monkeypatch, tmp_path, set_detection_bounds
):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    filename = tmp_path / "analysis.worm"
    monkeypatch.setattr(data_dialog, "show_save_dialog", lambda: str(filename))
    monkeypatch.setattr(data_dialog, "show_load_dialog", lambda: str(filename))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.StandardButton.Ok)
    data, payload = gen_dummy_recording(0.01, 3, 4)
    model = controller.app_model
    model.update_recording(
        data, payload["metadata"] | {"data_file": "legacy-recording"}, payload["recording_config"]
    )
    filtered = data.copy()
    filtered.iloc[:, 1:] *= -1
    model.update_filtered_data(filtered, applied_config=FilterConfig(0, False, False, invert_polarity=True))
    settings = model.export_state()
    try:
        controller.app_view.ui.actionSave_data.trigger()
        result = data_io.read_recording(filename)
        assert not isinstance(result, str), result
        raw, document = result
        pd.testing.assert_frame_equal(raw, data)
        assert document.analysis.filters.invert_polarity
        for key, value in payload["metadata"].items():
            assert document.metadata[key] == value
        model.new_recording()
        assert controller.analyze_speed_view.ui.stimulusComboBox.count() == 0

        controller.app_view.ui.actionLoad_data.trigger()
        assert model.recording_metadata == document.metadata | {"recording_file": filename.name}
        assert model.recording_setup == RecordedSetup.coerce(payload["recording_config"])
        pd.testing.assert_frame_equal(model.raw_data_df, data)
        pd.testing.assert_frame_equal(model.filtered_data_df, filtered)
        assert model.export_state() == settings
        controller.app_view.set_current_tab(controller.analyze_io_view)
        assert len(controller.analyze_io_view.responses) == 3
        controller.app_view.set_current_tab(controller.analyze_speed_view)
        assert controller.analyze_speed_view.ui.stimulusComboBox.count() == 3
        controller.app_view.set_current_tab(controller.analyze_tetanus_view)
        set_detection_bounds(controller.analyze_tetanus_view, end_ms=10)
        assert len(controller.analyze_tetanus_view.peak_markers.points()) == 6
    finally:
        controller.app_view.deleteLater()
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
        controller.app_view.deleteLater()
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
        model.update_recording(data, payload["metadata"], payload["recording_config"])
        filtered = data.copy()
        filtered["ai0_(V)"] *= 2
        model.update_filtered_data(filtered)
        assert all(draw.call_count == 0 for draw in draws)

        for view, draw in zip(views, draws, strict=True):
            controller.app_view.set_current_tab(view)
            assert draw.call_count == 1
            pd.testing.assert_frame_equal(draw.call_args.args[0], filtered)

        # Only the active Preview tab draws immediately. Already clean tabs skip activation.
        controller.app_view.set_current_tab(views[0])
        assert draws[0].call_count == 1
        controller.app_view.set_current_tab(views[-1])
        model.clear_recording()
        assert [draw.call_count for draw in draws] == [1, 1, 1, 2]
        # Only the Preview tab receives metadata. The others read the typed layout.
        draws[-1].assert_called_with(
            None, {}, RecordedSetup(), layout=controller.app_model.recording_layout(),
            preserve_range=False, preserve_x=False, refit_amplitude=True
        )

        controller.app_view.set_current_tab(views[0])
        assert draws[0].call_count == 2
        draws[0].assert_called_with(
            None, None, RecordedSetup(), layout=controller.app_model.recording_layout(),
            preserve_range=False, preserve_x=False, refit_amplitude=True
        )
    finally:
        controller.app_view.deleteLater()
        app.processEvents()


def test_analysis_tabs_share_pin_and_stimulus_selections(set_detection_bounds):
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
            data, payload["metadata"], payload["recording_config"]
        )
        window.set_current_tab(speed)
        speed.pins_selector.setText("3, 5-6")
        speed.pins_selector.editingFinished.emit()
        speed.ui.stimulusComboBox.setCurrentIndex(2)

        assert preview.ui.pinsLineEdit.text() == "3, 5-6"
        assert preview.ui.stimuliLineEdit.text() == "3"
        assert preview_changes.count() == 0
        assert not preview.curves
        assert controller.app_model.analysis.selection["pins"] == "3, 5-6"
        assert tetanus.stimuli_selector.text() == "3"
        assert tetanus.curve.getData()[0] is None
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
        assert [label.toPlainText() for label in speed.pin_labels] == ["6", "8"]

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
        set_detection_bounds(tetanus)
        assert tetanus.pin_selector.currentText().startswith("Pin 8:")
        tetanus.pin_selector.setCurrentIndex(1)
        tetanus.stimuli_selector.setText("1, 3")
        tetanus.stimuli_selector.editingFinished.emit()
        assert tetanus.pin_selector.currentText().startswith("Pin 2:")
        assert {marker.data()["number"] for marker in tetanus.peak_markers.points()} == {1, 3}
        assert preview.ui.pinsLineEdit.text() == "2"
        assert preview.ui.stimuliLineEdit.text() == "1, 3"
    finally:
        window.deleteLater()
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

    def assert_result_display(analysis_view):
        plot = (
            analysis_view.timing_plot
            if analysis_view is controller.analyze_speed_view
            else analysis_view.response_plot.plot_widget
        )
        assert plot.findChild(HoverCursor) is None
        assert plot.getAxis("left").grid and plot.getAxis("bottom").grid

    def visible_actions():
        visible = [action for action in menu.actions() if action.isVisible()]
        if len(visible) > 1:
            separators = [i for i, action in enumerate(visible) if action.isSeparator()]
            assert separators == [1, len(visible) - 2]
        return [
            action
            for action in visible
            if not action.isSeparator()
        ]

    try:
        assert [
            tabs.tabText(index) for index in range(tabs.count())
            if tabs.isTabVisible(index)
        ] == ["1. Design", "2. Record", "3. Overview", "4a. IO", "4b. Speed", "4c. Tetanus"]
        assert visible_actions() == [view.ui.actionDebug]

        view.set_current_tab(preview)
        assert visible_actions() == [
            preview.trace_clipping.action,
            preview.show_stimulus_onsets,
            preview.trace_panel.show_cursor,
            preview.trace_panel.show_grid,
            preview.trace_panel.show_unsmoothed,
            preview.show_all_metadata,
            view.ui.actionDebug,
        ]
        for analysis_view in views:
            view.set_current_tab(analysis_view)
            options = analysis_view.display_options
            assert visible_actions() == [
                analysis_view.trace_clipping.action, *options.actions,
                analysis_view.trace_panel.show_cursor, analysis_view.trace_panel.show_grid,
                analysis_view.trace_panel.show_unsmoothed,
                view.ui.actionDebug,
            ]
            assert all(action.isCheckable() for action in options.actions)
            assert options.detection_bounds.isChecked()
            assert not options.detection_lines.isChecked()
            assert not options.stimulus_onsets.isChecked()
            assert_result_display(analysis_view)

        data, payload = gen_dummy_recording(0.02, 3, 4)
        controller.app_model.update_recording(
            data, payload["metadata"], payload["recording_config"]
        )
        view.set_current_tab(preview)
        assert not preview.show_stimulus_onsets.isChecked()
        assert not preview.onset_lines
        assert preview.trace_panel.show_cursor.isChecked()
        assert not preview.trace_panel.show_grid.isChecked()
        preview.trace_panel.show_cursor.trigger()
        preview.trace_panel.show_grid.trigger()
        preview.show_stimulus_onsets.trigger()
        onsets = tuple(preview.onset_lines)
        assert onsets

        tetanus = views[-1]
        view.set_current_tab(tetanus)
        for action in tetanus.display_options.actions:
            action.trigger()
            assert action.isChecked() == (action is tetanus.display_options.detection_lines)
        tetanus.trace_clipping.action.trigger()
        assert tetanus.trace_clipping.action.isChecked()
        assert tuple(preview.onset_lines) == onsets

        view.set_current_tab(preview)
        assert not preview.show_stimulus_onsets.isChecked()
        assert not preview.onset_lines
        assert preview.trace_clipping.action.isChecked()
        assert visible_actions() == [
            preview.trace_clipping.action,
            preview.show_stimulus_onsets,
            preview.trace_panel.show_cursor,
            preview.trace_panel.show_grid,
            preview.trace_panel.show_unsmoothed,
            preview.show_all_metadata,
            view.ui.actionDebug,
        ]

        preview.show_stimulus_onsets.trigger()
        for analysis_view in views:
            view.set_current_tab(analysis_view)
            options = analysis_view.display_options
            assert options.stimulus_onsets.isChecked()
            assert not analysis_view.trace_panel.cursor.enabled
            assert analysis_view.plot_widget.getAxis("left").grid
            assert_result_display(analysis_view)
            assert not options.detection_bounds.isChecked()
            assert options.detection_lines.isChecked()
            assert not options.minimum.isChecked()
            assert not options.maximum.isChecked()
            assert analysis_view.trace_clipping.action.isChecked()

        view.set_current_tab(controller.protocol_view)
        assert visible_actions() == [view.ui.actionDebug]
    finally:
        view.deleteLater()
        app.processEvents()


def test_unsmoothed_overlay_shares_corrections_and_reuses_samples_across_sigma_changes():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    window = controller.app_view
    model = controller.app_model
    preview = controller.preview_view
    stack = preview.trace_panel.stack
    data, payload = gen_dummy_recording(0.02, 3, 4)
    column = next(name for name in data if name != "t_(s)")
    data[column] += 0.3

    def wait_for_overlay():
        for _ in range(500):
            if stack.overlays:
                return
            QTest.qWait(10)
        pytest.fail("Overlay did not finish.")

    def smooth(sigma):
        config = FilterConfig(0, False, True, gaussian_sigma_ms=sigma, invert_polarity=True)
        filtered = filter_recording(data, config, model.recording_rate_hz)
        model.update_filtered_data(filtered, applied_config=config)

    try:
        window.set_current_tab(preview)
        model.update_recording(data, payload["metadata"], payload["recording_config"])
        smooth(0.2)
        assert not stack.overlays
        foreground = stack.curves[0].getOriginalDataset()[1]
        preview.trace_panel.show_unsmoothed.trigger()
        wait_for_overlay()
        overlay = stack.overlays[0]
        assert overlay.zValue() < stack.curves[0].zValue()
        assert overlay.opacity() == 1  # Avoid applying the pen alpha twice.
        assert overlay.curve.opts["pen"].color().alphaF() == pytest.approx(0.28, abs=1e-4)
        assert stack.curves[0].curve.opts["pen"].color().alphaF() == 1
        assert overlay.baseline is None
        np.testing.assert_array_equal(stack.curves[0].getOriginalDataset()[1], foreground)
        expected = data[column].median() - data[column].to_numpy()
        original = overlay.getOriginalDataset()[1]
        np.testing.assert_allclose(original, expected)

        smooth(0.4)
        assert overlay.getOriginalDataset()[1] is original
        for tab in (controller.analyze_io_view, controller.analyze_speed_view,
                    controller.analyze_tetanus_view):
            window.set_current_tab(tab)
            other = tab.trace_panel.stack
            assert other.source is stack.source
            assert len(other.overlays) == len(other.curves) > 0
            for back, front in zip(other.overlays, other.curves, strict=True):
                assert back.pos() == front.pos()
                np.testing.assert_array_equal(
                    back.getOriginalDataset()[0], front.getOriginalDataset()[0]
                )

        window.set_current_tab(preview)
        smooth(0)
        assert not stack.overlays
        smooth(0.2)
        wait_for_overlay()
        preview.trace_panel.show_unsmoothed.trigger()
        assert not stack.overlays
    finally:
        window.deleteLater()
        app.processEvents()


def test_edit_filtering_opens_shared_window_and_defers_hidden_draws(
    monkeypatch, apply_filter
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
    window = controller.filter_view
    editor = window.filter_controls
    tabs = controller.app_view.ui.tabWidget
    action = controller.app_view.ui.actionFiltering
    draws = [MagicMock() for _ in views]
    for view, draw in zip(views, draws, strict=True):
        monkeypatch.setattr(view, "set_data", draw)

    try:
        assert action in controller.app_view.ui.menuEdit.actions()
        assert window.isWindow() and not window.isVisible()
        assert all(view.findChild(FilterControls) is None for view in views)
        assert not editor.smoothing_enabled.isEnabled()

        raw, payload = gen_dummy_recording(0.01, 3, 4)
        original = raw.copy()
        model.update_recording(raw, payload["metadata"], payload["recording_config"])
        controller.app_view.set_current_tab(views[-1])

        action.trigger()
        assert window.isVisible()
        assert tabs.currentWidget() is views[-1].parentWidget()
        editor.smoothing_enabled.setChecked(True)
        assert editor.gaussian_slider.isEnabled()

        # Wait for an update while the filter slider is still held down.
        editor.gaussian_slider.setSliderDown(True)
        update = QEventLoop()
        model.filtered_data_changed.connect(update.quit)
        editor.gaussian_slider.setSliderPosition(230)
        QTimer.singleShot(3000, update.quit)
        update.exec()
        model.filtered_data_changed.disconnect(update.quit)

        assert editor.gaussian_slider.isSliderDown()
        assert model.filtered_data_df is not None
        assert model.applied_filter_config is not None
        assert not model.filtered_data_df.equals(raw)
        assert model.raw_data_df is not None
        pd.testing.assert_frame_equal(model.raw_data_df, original)
        assert editor.to_config() == model.filter_config
        assert [draw.call_count for draw in draws] == [0, 0, 0, 2]
        pd.testing.assert_frame_equal(draws[-1].call_args.args[0], model.filtered_data_df)
        editor.gaussian_slider.setSliderDown(False)

        window.close()
        model.update_filtered_data(original)
        controller.app_view.set_current_tab(views[0])
        draws[0].assert_called_once()
        pd.testing.assert_frame_equal(draws[0].call_args.args[0], original)

        action.trigger()
        assert window.isVisible()
        assert tabs.currentWidget() is views[0].parentWidget()
        model.update_filter_config(FilterConfig(0, False, True, gaussian_sigma_ms=0.25))
        assert editor.to_config() == model.filter_config
        monkeypatch.setattr(
            "app.feature.filter.filter_controller.filter_recording",
            MagicMock(side_effect=ValueError("Invalid sample rate")),
        )
        editor.gaussian_sigma.setValue(0.5)
        apply_filter(controller.filter_controller)
        assert "Could not apply filters" in editor.status.text()

        model.clear_recording()
        assert editor.to_config() == model.filter_config
        assert not editor.smoothing_enabled.isEnabled()
    finally:
        controller.app_view.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("case", ["cancel", "invalid_archive", "missing_json", "invalid_json"])
def test_failed_recording_load_preserves_recording(monkeypatch, tmp_path, case):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    data, payload = gen_dummy_recording(0.01, 3, 4)
    model.update_recording(data, payload["metadata"], payload["recording_config"])
    path = tmp_path / "broken.worm"
    if case == "invalid_archive":
        path.write_text("invalid archive")
    elif case != "cancel":
        with ZipFile(path, "w") as archive:
            archive.writestr("broken.csv", data.to_csv(index=False))
            if case == "invalid_json":
                archive.writestr("broken.json", "{")

    monkeypatch.setattr(
        data_dialog, "show_load_dialog", lambda: None if case == "cancel" else str(path)
    )
    messages = []
    monkeypatch.setattr(QMessageBox, "exec", lambda dialog: messages.append(dialog.windowTitle()))
    view = controller.app_view
    previous_page = view.ui.tabWidget.currentWidget()
    try:
        view.ui.actionLoad_data.trigger()
        assert model.recording_metadata == payload["metadata"]
        assert model.recording_setup == RecordedSetup.coerce(payload["recording_config"])
        pd.testing.assert_frame_equal(model.raw_data_df, data)
        assert model.has_unsaved_recording
        assert view.ui.tabWidget.currentWidget() is previous_page
        assert not view.recent_menu.isEnabled()
        assert messages == ([] if case == "cancel" else ["Load recording"])
    finally:
        view.deleteLater()
        app.processEvents()


@pytest.mark.parametrize(
    ("method", "chooser", "file_operation", "title", "filename"),
    [
        (
            "save_recording",
            "show_save_dialog",
            "write_recording",
            "Save recording",
            "test.worm",
        ),
        (
            "load_recording",
            "show_load_dialog",
            "read_recording",
            "Load recording",
            "test.worm",
        ),
        (
            "export_raw_data",
            "show_export_dialog",
            "export_csv",
            "Export raw data",
            "test.csv",
        ),
        (
            "export_filtered_data",
            "show_export_dialog",
            "export_csv",
            "Export filtered data",
            "test.csv",
        ),
        (
            "save_stimulus_state",
            "show_save_json_dialog",
            "write_metadata",
            "Save design",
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
    chosen_path = tmp_path / filename
    monkeypatch.setattr(data_dialog, chooser, lambda *args: str(chosen_path))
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
        assert messages == [
            (
                title,
                f"Could not {title.lower()}.\n\nPermission denied.",
                details,
            )
        ]
    finally:
        controller.app_view.deleteLater()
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
        controller.app_view.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("error", [None, RuntimeError("Device disconnected")])
def test_record_button_runs_protocol_and_reports_errors(monkeypatch, error):
    app = QApplication.instance() or QApplication([])
    messages = []
    monkeypatch.setattr(
        QMessageBox, "exec", lambda dialog: messages.append(dialog.text())
    )
    controller = AppController()
    controller.nidaq_model.set_discovery_state("Dev9", "Dev9", DeviceLimits(250000, 250000, 0, 833333, 0))
    controller.nidaq_controller.run = MagicMock(side_effect=error)
    try:
        controller.app_view.set_current_tab(controller.protocol_view)
        controller.protocol_view.ui.pushButton.click()

        expected = controller.preview_view if error is None else controller.protocol_view
        assert controller.app_view.ui.tabWidget.currentWidget() is expected.parentWidget()
        controller.nidaq_controller.run.assert_called_once()
        # The capture runs through the background helper, parented to the main window.
        (runner,) = controller.nidaq_controller.run.call_args.args
        assert runner.func is run_in_background
        assert runner.keywords == {"parent": controller.app_view}
        assert messages == ([] if error is None else [f"Recording failed: {error}"])
        assert controller.protocol_view.ui.actualSampleRateLabel.text() == "15.625 kHz"
    finally:
        controller.app_view.close()
        app.processEvents()


def test_recording_round_trip_preserves_recorded_settings(
    monkeypatch, tmp_path
):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    filename = str(tmp_path / "recording.worm")
    save_picker = MagicMock(return_value=filename)
    load_picker = MagicMock(return_value=filename)
    monkeypatch.setattr(data_dialog, "show_save_dialog", save_picker)
    monkeypatch.setattr(data_dialog, "show_load_dialog", load_picker)
    monkeypatch.setattr("app.shared.recording_schema.getpass.getuser", lambda: "student")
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
        "recorded_at": "2026-12-05T13:14:15+01:00",
        "recorded_by": "lab-user",
        "sample_rate_hz": 1000.0,
        "samples_per_stimulus": 2,
        "stimulus_count": 2,
        "total_samples": 4,
        "column_to_pin": {"ai0_(V)": 1, "ai1_(V)": 2},
        "pin_spacing_mm": 4.25,
    }
    config = {
        "stim_config": StimulusConfig(0.002, 3.0, [], n_steps=2).to_dict(),
        "protocol_config": {
            "positive_channel": 0,
            "negative_channel": 1,
            "hold_negative_at_zero": False,
            "selected_pins": [1, 2],
            "sample_rate_divider": 1,
        },
    }
    observed_metadata = []
    controller.app_model.recording_changed.connect(
        lambda: observed_metadata.append(dict(controller.app_model.recording_metadata))
    )
    try:
        controller.app_model.update_recording(data, metadata, config)
        assert observed_metadata == [metadata]
        preview = controller.preview_view
        controller.app_view.set_current_tab(preview)
        metadata_editor = preview.ui.recordingMetadataTextEdit
        metadata_title = preview.ui.title_recording_metadata
        assert metadata_title.text() == "Recording metadata"
        assert not metadata_title.isHidden()
        assert "Total duration · 0.004 s" in metadata_editor.toPlainText()
        assert "Recorded by · lab-user" in metadata_editor.toPlainText()
        assert "Stimulated pins · 1 (+), 2 (−)" in metadata_editor.toPlainText()
        assert "Measured pins · 1, 2" in metadata_editor.toPlainText()
        assert "Recording metadata" not in metadata_editor.toPlainText()

        # Changing controls must not change the settings saved with the recording.
        controller.app_model.update_stim_config(StimulusConfig(0.1, 3.0, [], n_steps=5))
        controller.save_recording()
        save_picker.assert_called_once()
        assert messages == [("Recording saved", filename)]
        assert list(tmp_path.iterdir()) == [tmp_path / "recording.worm"]
        with ZipFile(filename) as archive:
            assert set(archive.namelist()) == {"recording.csv", "recording.json"}
            saved = json.loads(archive.read("recording.json"))
        assert set(saved) == {"schema_version", "file", "recording", "design", "protocol", "analysis"}
        assert saved["design"]["stimulus_count"] == 2
        assert saved["protocol"]["positive_pin"] == 1
        assert saved["protocol"]["negative_pin"] == 2
        for key, value in metadata.items():
            assert saved["recording"][key] == value
        assert saved["file"]["data_file"] == "recording.csv"
        assert saved["file"]["metadata_file"] == "recording.json"
        assert saved["recording"]["duration_s"] == pytest.approx(0.004)
        assert saved["file"]["saved_by"] == "student"
        assert metadata_editor.isReadOnly()
        assert "File · recording.worm" in metadata_editor.toPlainText()
        controller.app_model.clear_recording()
        assert not metadata_editor.isHidden()
        assert not metadata_title.isHidden()
        assert metadata_editor.toPlainText() == "No data loaded yet."

        controller.app_view.set_current_tab(controller.stimulus_view)
        controller.app_view.ui.actionLoad_data.trigger()
        load_picker.assert_called_once()
        assert messages == [("Recording saved", filename)]
        assert controller.app_view.ui.tabWidget.currentWidget() is preview.parentWidget()
        assert controller.app_model.raw_data_df is not None
        pd.testing.assert_frame_equal(controller.app_model.raw_data_df, data)
        assert controller.app_model.recording_metadata == saved["file"] | saved["recording"] | {"recording_file": "recording.worm"}
        assert controller.app_model.recording_setup == RecordedSetup.coerce(config)
        assert controller.app_model.stim_config.n_steps == 5
        assert len(preview.curves) == 2
        x, y = preview.curves[0].getOriginalDataset()
        np.testing.assert_array_equal(x, data["t_(s)"])
        np.testing.assert_array_equal(y, data["ai0_(V)"])
        summary = metadata_editor.toPlainText()
        assert "Recording datetime · 2026-12-05 13:14:15" in summary
        assert "Saved at" not in summary
        assert "Recorded by · lab-user" in summary
        assert "Stimulated pins · 1 (+), 2 (−)" in summary
        assert "Measured pins · 1, 2" in summary
        assert "Pin channels" not in summary
        assert "Pin spacing" not in summary
        assert "Saved by" not in summary
        assert "recording.worm" in summary and "recording.json" not in summary

        action = preview.show_all_metadata
        assert action in controller.app_view.ui.menuView.actions()
        assert action.text() == "Show all metadata"
        assert action.isCheckable() and not action.isChecked()
        action.trigger()
        preview_text = metadata_editor.toPlainText()
        assert metadata["recorded_at"] in preview_text
        assert "Raw data · recording.csv" in preview_text
        assert "Metadata file · recording.json" in preview_text
        assert "Sample rate · 1 kHz\nTotal duration · 0.004 s" in preview_text
        assert 'Pin channels · {"ai0_(V)": 1, "ai1_(V)": 2}' in preview_text
        assert "Samples per stimulus · 2" in preview_text
        assert "Pin spacing (mm) · 4.25" in preview_text
        assert "Saved by · student" in preview_text
        assert saved["file"]["saved_at"] not in preview_text
        action.trigger()
        assert metadata_editor.toPlainText() == summary

        preview.set_recording_metadata({"saved_by": "student", "saved_at": "2026-12-06T09:30:00"})
        assert "Recording datetime · Unknown" in metadata_editor.toPlainText()
        assert "2026-12-06" not in metadata_editor.toPlainText()
        assert "Saved by · student" in metadata_editor.toPlainText()
        assert "Recorded by" not in metadata_editor.toPlainText()
    finally:
        controller.app_view.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("use_picker", [True, False])
def test_csv_is_export_only_even_with_matching_json(monkeypatch, tmp_path, use_picker):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    filename = tmp_path / "legacy.csv"
    data = pd.DataFrame({"t_(s)": [0.0, 0.001], "ai0_(V)": [0.1, 0.2]})
    data.to_csv(filename, index=False)
    filename.with_suffix(".json").write_text("{}")
    monkeypatch.setattr(data_dialog, "show_load_dialog", lambda: str(filename))
    messages = []
    monkeypatch.setattr(QMessageBox, "exec", lambda dialog: messages.append(dialog.text()))
    try:
        if use_picker:
            controller.app_view.ui.actionLoad_data.trigger()
        else:
            controller.load_recording(str(filename))
        assert controller.app_model.raw_data_df is None
        assert not controller.app_view.recent_menu.isEnabled()
        assert len(messages) == 1 and ".worm" in messages[0]
    finally:
        controller.app_view.close()
        app.processEvents()


def test_app_starts_on_stimulus_tab(monkeypatch):
    monkeypatch.setattr("app.feature.nidaq.device_polling.System.local", lambda: MagicMock(devices=[]))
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
def test_new_recording_requires_confirmation(monkeypatch, confirm):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    model.update_stim_config(StimulusConfig(0.1, 1.5, [], n_steps=2))
    model.update_protocol_config(ProtocolConfig(2, 3, [5], 4))
    model.update_filter_config(FilterConfig(250.0, False, False))
    data = pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [0.1, 0.2]})
    model.update_recording(data, {"run": 3}, {})
    original_state = model.export_state()
    tabs = controller.app_view.ui.tabWidget
    controller.app_view.set_current_tab(controller.protocol_view)
    original_tab = tabs.currentWidget()
    dialogs = []

    def answer(dialog):
        dialogs.append(dialog)
        assert model.export_state() == original_state
        pd.testing.assert_frame_equal(model.raw_data_df, data)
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
        for label in ("Recording data", "Stimulus design", "Recording protocol", "Filter settings"):
            assert label in dialogs[0].text()
        if confirm:
            assert not model.unsaved_changes()
            assert tabs.currentWidget() is controller.stimulus_view.parentWidget()
            assert model.stim_config == DEFAULT_STIMULUS_CONFIG
            assert model.protocol_config == DEFAULT_PROTOCOL_CONFIG
            assert model.filter_config == DEFAULT_FILTER_CONFIG
            assert model.raw_data_df is None
            assert model.filtered_data_df is None
            assert model.recording_metadata == {}
        else:
            assert tabs.currentWidget() is original_tab
            assert model.export_state() == original_state
            pd.testing.assert_frame_equal(model.raw_data_df, data)
            assert model.recording_metadata == {"run": 3}
    finally:
        controller.app_view.deleteLater()
        app.processEvents()


@pytest.mark.parametrize(
    "action_name",
    ["actionReset_stimulus", "actionReset_protocol", "actionClear_data", "actionClear_filter"],
)
def test_cancel_edit_action_preserves_state(monkeypatch, action_name):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    model.update_stim_config(StimulusConfig(0.1, 1.5, [], n_steps=2))
    model.update_protocol_config(ProtocolConfig(2, 3, [5], 4))
    model.update_filter_config(FilterConfig(250.0, False, False))
    data = pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [0.1, 0.2]})
    model.update_recording(data, {"run": 3}, {})
    original_state = model.export_state()
    dialogs = []

    def cancel(dialog):
        dialogs.append(dialog.icon())
        assert model.export_state() == original_state
        pd.testing.assert_frame_equal(model.raw_data_df, data)
        assert dialog.defaultButton() == dialog.button(
            QMessageBox.StandardButton.Cancel
        )
        return QMessageBox.StandardButton.Cancel

    monkeypatch.setattr(QMessageBox, "exec", cancel)
    try:
        getattr(controller.app_view.ui, action_name).trigger()
        assert dialogs == [QMessageBox.Icon.Question]
        assert model.export_state() == original_state
        pd.testing.assert_frame_equal(model.raw_data_df, data)
        pd.testing.assert_frame_equal(model.filtered_data_df, data)
        assert model.recording_metadata == {"run": 3}
    finally:
        controller.app_view.deleteLater()
        app.processEvents()


def test_clear_design_skips_redundant_undo_steps_at_custom_limit(reset_messages):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    history = controller.stimulus_controller.history
    try:
        model.set_stimulus_voltage_limit(0.75)
        default = model.stim_config
        edited = StimulusConfig(0.01, 0.75, [], n_steps=3)
        history.edit(edited)
        controller.stimulus_view.stimulus_cards.select_step(2)
        controller.app_view.ui.actionReset_stimulus.trigger()
        assert model.stim_config == default
        assert controller.stimulus_view.stimulus_cards.current_step == 0

        controller.app_view.ui.actionReset_stimulus.trigger()
        history.undo()
        assert model.stim_config == edited
    finally:
        controller.app_view.deleteLater()
        app.processEvents()


def test_clear_filter_preserves_recording_and_discards_draft(reset_messages):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    ui = controller.app_view.ui
    controls = controller.filter_controller.controls
    raw = pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [0.1, 0.2]})

    try:
        assert ui.actionFiltering.text() == "Filter..."
        actions = ui.menuEdit.actions()
        assert actions[actions.index(ui.actionClear_data) + 1] == ui.actionClear_filter
        assert ui.actionClear_filter.text() == "Clear filter"

        model.update_recording(raw, {"run": 3})
        config = FilterConfig(0, False, False, invert_polarity=True)
        model.update_filtered_data(raw.assign(pin1=-raw.pin1), applied_config=config)
        controls.auto_apply.setChecked(False)
        controls.smoothing_enabled.click()
        controls.gaussian_sigma.setValue(0.5)
        controls.subtract_smoothed.click()
        assert controller.filter_controller.has_unapplied_changes()

        ui.actionClear_filter.trigger()
        assert model.filter_config == controls.to_config() == DEFAULT_FILTER_CONFIG
        assert model.applied_filter_config is None
        assert not controller.filter_controller.has_unapplied_changes()
        assert not controls.auto_apply.isChecked()
        assert not controls.subtract_smoothed.isChecked()
        assert controls.gaussian_sigma.value() == 0.025
        assert model.recording_metadata == {"run": 3}
        pd.testing.assert_frame_equal(model.filtered_data_df, raw)
        pd.testing.assert_frame_equal(model.raw_data_df, raw)
    finally:
        controller.app_view.close()
        app.processEvents()


def test_clear_data_preserves_settings(reset_messages):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    model = controller.app_model
    model.update_recording(pd.DataFrame({"t_(s)": [0.0, 0.001], "pin1": [0.1, 0.2]}))
    model.update_recording_metadata({"run": 3}, RecordedSetup(design=DEFAULT_STIMULUS_CONFIG))
    state = model.export_state()
    try:
        controller.app_view.ui.actionClear_data.trigger()
        assert model.raw_data_df is None
        assert model.filtered_data_df is None
        assert model.recording_metadata == {}
        assert model.recording_setup == RecordedSetup()
        assert model.export_state() == state
        assert controller.analyze_io_view.curve.getData() == (None, None)
        assert reset_messages == []
    finally:
        controller.app_view.close()
        app.processEvents()


def test_load_data_action_is_connected(monkeypatch):
    app = QApplication.instance() or QApplication([])
    load_requests = []

    monkeypatch.setattr(
        AppController,
        "load_recording",
        lambda self: load_requests.append(True),
    )

    controller = AppController()
    controller.app_view.ui.actionLoad_data.trigger()
    app.processEvents()

    assert load_requests == [True]
    controller.app_view.close()
    app.processEvents()


def test_file_and_edit_menus_omit_standalone_protocol_actions():
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    try:
        ui = controller.app_view.ui
        for menu in (ui.menuFile, ui.menuEdit):
            actions = menu.actions()
            assert not any("protocol" in action.text().lower() for action in actions)
            assert not any(a.isSeparator() and b.isSeparator() for a, b in itertools.pairwise(actions))
    finally:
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
    model = controller.app_model
    model.update_stim_config(StimulusConfig(0.1, 1.5, [], n_steps=2))
    assert model.unsaved_changes()
    controller.save_stimulus_state()
    assert not model.unsaved_changes()

    assert writes[0][0].endswith("test.stimulus.json")
    assert set(writes[0][1]) == {"schema_version", "design"}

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
    model = controller.app_model
    model.update_protocol_config(ProtocolConfig(2, 3, [5], 4))
    model.update_filter_config(FilterConfig(0, False, True))
    assert model.unsaved_changes()
    controller.save_protocol_state()
    assert not model.unsaved_changes()

    assert writes[0][0].endswith("test.protocol.json")
    assert set(writes[0][1]) == {"schema_version", "protocol", "filters"}
    assert len(writes) == 1

    controller.app_view.close()
    app.processEvents()


@pytest.mark.parametrize("draft", [False, True])
def test_load_protocol_restores_settings(monkeypatch, tmp_path, draft):
    app = QApplication.instance() or QApplication([])
    controller = AppController()
    filename = tmp_path / "test.protocol.json"
    monkeypatch.setattr(data_dialog, "show_save_json_dialog", lambda: str(filename))
    monkeypatch.setattr(data_dialog, "show_load_json_dialog", lambda: str(filename))
    state = controller.app_model.export_state()
    state["protocol_config"]["sample_rate_divider"] = 8
    state["protocol_config"]["selected_pins"] = list(range(1, 17))
    state["filter_config"].update(gaussian_sigma_ms=0.025, invert_polarity=True)
    if draft:
        state["protocol_config"].update(positive_channel=[0, 4], negative_channel=[])
    try:
        import_settings(controller.app_model, state)
        controller.save_protocol_state()
        controller.app_model.new_recording()
        controller.load_protocol_state()
        assert not controller.app_model.unsaved_changes()
        assert controller.app_model.export_state()["protocol_config"] == state["protocol_config"]
        assert controller.protocol_view.ui.sampleRateDividerComboBox.currentData() == 8
        assert controller.filter_view.filter_controls.to_config() == FilterConfig(**state["filter_config"])
        controller.nidaq_model.set_discovery_state("Dev9", "Dev9", DeviceLimits(250000, 250000, 0, 833333, 0))
        assert controller.protocol_view.ui.pushButton.isEnabled() == (not draft)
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

    assert reset_messages == []
    assert controller.app_model.stim_config == DEFAULT_STIMULUS_CONFIG
    assert controller.app_model.protocol_config == DEFAULT_PROTOCOL_CONFIG
    assert controller.app_model.filter_config == DEFAULT_FILTER_CONFIG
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
        for index, button in enumerate(controller.protocol_view.recording_buttons, start=1)
        if button.isChecked()
    ] == list(DEFAULT_PROTOCOL_CONFIG.selected_pins)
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

    controller.protocol_view.recording_buttons[0].click()
    controller.protocol_view.recording_buttons[-1].click()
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
        for index, button in enumerate(controller.protocol_view.recording_buttons, start=1)
        if button.isChecked()
    ] == list(DEFAULT_PROTOCOL_CONFIG.selected_pins)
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

    assert controller.app_model.protocol_config.selected_pins == ()

    controller.app_view.ui.actionReset_protocol.trigger()
    app.processEvents()

    assert [
        index
        for index, button in enumerate(controller.protocol_view.recording_buttons, start=1)
        if button.isChecked()
    ] == list(DEFAULT_PROTOCOL_CONFIG.selected_pins)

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


def test_sample_rates_always_use_si_prefixes(monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = FakeSettings()
    settings.values["ui/sample_rate_si"] = False
    monkeypatch.setattr("app.app_controller.create_app_settings", lambda: settings)
    controller = AppController()

    try:
        controller.app_model.update_protocol_config(ProtocolConfig(0, 1, [3, 5, 7, 9], 4))
        view = controller.protocol_view
        assert view.ui.maxSampleRateLabel.text() == "62.5 kHz"
        assert view.ui.actualSampleRateLabel.text() == "15.625 kHz"
        assert view.actual_sample_rate_hz == 15625

        preview = controller.preview_view
        preview.show_all_metadata.setChecked(True)
        preview.set_recording_metadata({"sample_rate_hz": 15625, "stimulation_rate_hz": 500000})
        text = preview.ui.recordingMetadataTextEdit.toPlainText()
        assert "Sample rate · 15.625 kHz" in text
        assert "Stimulation rate · 500 kHz" in text
    finally:
        controller.app_view.deleteLater()
        app.processEvents()


def test_analysis_scale_follows_recordings_and_remembers_manual_value(monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = FakeSettings()
    monkeypatch.setattr("app.app_controller.create_app_settings", lambda: settings)
    controller = AppController()
    try:
        preferences = controller.preferences_view
        spin = preferences.analysis_scale_spin
        auto = preferences.analysis_scale_auto
        assert auto.isChecked() and not spin.isEnabled()
        assert spin.value() == 1

        model = controller.app_model
        data, saved = gen_dummy_recording(0.02, 3, 4)
        data.iloc[:, 1:] = -0.25
        model.update_recording(data, saved["metadata"], saved["recording_config"])
        assert spin.value() == pytest.approx(0.3)

        preview = controller.preview_view
        controller.app_view.set_current_tab(preview)
        preview.vertical_zoom.slider.setValue(100)
        preview.plot_widget.setXRange(0.002, 0.008, padding=0)
        times = preview.plot_widget.viewRange()[0]
        auto.setChecked(False)
        assert spin.isEnabled() and spin.value() == pytest.approx(0.3)
        spin.setValue(0.125)
        assert preview.trace_panel.spacing == pytest.approx(0.025)
        assert preview.plot_widget.viewRange()[0] == pytest.approx(times)

        data.iloc[:, 1:] = 0.5
        model.update_recording(data, saved["metadata"], saved["recording_config"])
        assert spin.value() == 0.125
        for view in (
            controller.analyze_io_view,
            controller.analyze_speed_view,
            controller.analyze_tetanus_view,
        ):
            controller.app_view.set_current_tab(view)
            assert view.trace_panel.spacing == pytest.approx(0.025)

        auto.setChecked(True)
        assert spin.value() == pytest.approx(0.6)
        assert controller.analyze_tetanus_view.trace_panel.spacing == pytest.approx(0.12)
        filtered = data.copy()
        filtered.iloc[:, 1:] *= 0.5
        model.update_filtered_data(filtered)
        assert spin.value() == pytest.approx(0.6)
        auto.setChecked(False)
        spin.setValue(0.002)
    finally:
        controller.app_view.deleteLater()
        app.processEvents()

    restored = AppController()
    try:
        assert not restored.preferences_view.analysis_scale_auto.isChecked()
        assert restored.preferences_view.analysis_scale_spin.value() == 0.002
        assert restored.app_model.analysis.manual_scale_v == 0.002
    finally:
        restored.app_view.close()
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
        assert preferences.pin_spacing_spin.value() == 3.0
        assert preferences.stimulus_voltage_limit_spin.maximum() == 1.5
        assert preferences.stimulus_voltage_limit_spin.value() == 1.5
        assert model.analysis.pin_spacing_mm == 3

        preferences.pin_spacing_spin.setValue(4.5)
        preferences.stimulus_voltage_limit_spin.setValue(0.4)
        assert settings.values["hardware/pin_spacing_mm"] == 4.5
        assert settings.values["hardware/stimulus_voltage_limit_v"] == 0.4
        assert model.analysis.pin_spacing_mm == 4.5
        assert stimulus.plotWidget.viewRange()[1] == pytest.approx([-0.42, 0.42])
        assert model.stim_config.limit_v == 0.4
        assert model.stim_config.stim.pulses[0].amp_v == 0.5
        samples, _ = model.stim_generator.sample_all(10_000)
        assert samples.max() == 0.4
        assert samples.min() == -0.4

        settings.values.update({
            "hardware/pin_spacing_mm": 4.0,
            "hardware/stimulus_voltage_limit_v": 2.5,
        })
        controller.restore_preferences()
        assert preferences.pin_spacing_spin.value() == 4.0
        assert preferences.stimulus_voltage_limit_spin.value() == 1.5
        assert settings.values["hardware/stimulus_voltage_limit_v"] == 1.5
        assert model.analysis.pin_spacing_mm == 4
        assert model.stim_config.limit_v == 1.5
        assert stimulus.plotWidget.viewRange()[1] == pytest.approx([-1.575, 1.575])

        with pytest.raises(ValueError, match="at most 1[.]5 V"):
            model.set_stimulus_voltage_limit(1.5001)
        assert model.stim_config.limit_v == 1.5
    finally:
        controller.app_view.close()
        app.processEvents()


@pytest.mark.usefixtures("enable_record_preview")
def test_plots_stay_light_with_a_saved_dark_preference(monkeypatch):
    app = QApplication.instance() or QApplication([])
    settings = FakeSettings()
    settings.values["ui/dark_plots"] = True
    monkeypatch.setattr("app.app_controller.create_app_settings", lambda: settings)
    controller = AppController()
    try:
        controller.app_view.set_current_tab(controller.protocol_view)
        record_plot = controller.protocol_view.sampled_stimulus_plot
        cards = controller.stimulus_view.stimulus_cards
        controls = [
            cards, controller.stimulus_view.amplitude_slider.slider,
            controller.protocol_view.sampled_stimulus_selector,
            controller.preview_view.vertical_zoom.slider,
            controller.analyze_speed_view.vertical_zoom.slider,
        ]

        for plot in (record_plot, controller.preview_view.plot_widget):
            assert plot.backgroundBrush().color().name() == "#ffffff"
            assert plot.getAxis("left").textPen().color().name() == "#000000"

        for control in controls:
            assert control.palette().window().color().name() == "#ffffff"
            assert control.palette().windowText().color().name() == "#000000"

        icon = cards.model().index(1, 0).data(Qt.ItemDataRole.DecorationRole)
        image = icon.pixmap(cards.iconSize()).toImage()
        assert image.pixelColor(0, 0).name() == "#ffffff"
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
