"""Blocking file and device work runs off the GUI thread behind a modal busy dialog."""

import threading
import time
from dataclasses import replace
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton, QWidget

from app.app_controller import AppController
from app.app_model import AppModel, Change
from app.feature.filter import filters as filters_module
from app.feature.filter.filter_config import FilterConfig
from app.shared import background, data_dialog, data_io
from app.shared.background import _BusyDialog, run_in_background
from app.shared.data_io import read_recording
from tools.worm_recording_gen import gen_dummy_recording


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def _busy_dialogs():
    return [w for w in QApplication.topLevelWidgets() if isinstance(w, _BusyDialog) and w.isVisible()]


def test_result_and_exceptions_cross_the_worker_boundary(app):
    assert run_in_background(lambda a, b: a + b, 2, 3, label="x") == 5
    names = run_in_background(lambda: threading.current_thread().name, label="x")
    assert names != threading.current_thread().name
    assert names.startswith("background")

    with pytest.raises(ValueError, match="worker failed"):
        run_in_background(lambda: (_ for _ in ()).throw(ValueError("worker failed")), label="x")
    # The cursor and input are restored even when the work fails.
    assert QApplication.overrideCursor() is None


def test_gui_keeps_running_and_input_is_blocked_until_done(app, monkeypatch):
    monkeypatch.setattr(background, "BUSY_DIALOG_DELAY_MS", 60)
    window = QWidget()
    button = QPushButton("Record", window)
    clicks = []
    button.clicked.connect(lambda: clicks.append(True))
    window.show()
    QTest.qWaitForWindowExposed(window)

    ticks = []
    timer = QTimer()
    timer.timeout.connect(lambda: ticks.append(time.perf_counter()))
    timer.start(10)
    seen = {}

    def during_work():
        # Before the dialog appears: input is discarded by the event filter.
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        seen["cursor"] = QApplication.overrideCursor().shape()

    def while_dialog_visible():
        dialogs = _busy_dialogs()
        seen["dialogs"] = dialogs
        if dialogs:
            seen["modality"] = dialogs[0].windowModality()
            seen["label"] = dialogs[0].labelText()
            # Escape and the close button cannot hide the dialog while working.
            dialogs[0].reject()
            dialogs[0].close()
            seen["still_visible"] = dialogs[0].isVisible()
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)

    QTimer.singleShot(20, during_work)
    QTimer.singleShot(200, while_dialog_visible)
    started = time.perf_counter()
    assert run_in_background(time.sleep, 0.4, label="Saving test.worm…", parent=window) is None
    timer.stop()

    assert clicks == []
    assert seen["cursor"] == Qt.CursorShape.WaitCursor
    assert len(seen["dialogs"]) == 1
    assert seen["modality"] == Qt.WindowModality.ApplicationModal
    assert seen["label"] == "Saving test.worm…"
    assert seen["still_visible"]
    # The event loop kept running: timers fired throughout the work.
    assert len([t for t in ticks if t > started]) >= 15

    # Afterwards the dialog is gone and input works again.
    app.processEvents()
    assert _busy_dialogs() == []
    assert QApplication.overrideCursor() is None
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert clicks == [True]
    window.close()


def test_short_work_never_shows_the_dialog(app, monkeypatch):
    shown = MagicMock()
    monkeypatch.setattr(_BusyDialog, "show", shown)
    run_in_background(time.sleep, 0.02, label="x")
    shown.assert_not_called()


def _save_and_load(controller, monkeypatch, path, threads):
    monkeypatch.setattr(data_dialog, "show_save_dialog", lambda: str(path))
    monkeypatch.setattr(data_dialog, "show_load_dialog", lambda: str(path))
    monkeypatch.setattr(QMessageBox, "exec", lambda dialog: QMessageBox.StandardButton.Yes)
    for name in ("write_recording", "read_recording"):
        original = getattr(data_io, name)

        def record(*args, _original=original, _name=name):
            threads[_name] = threading.current_thread()
            return _original(*args)

        monkeypatch.setattr(data_io, name, record)
    original_filter = filters_module.filter_recording

    def record_filter(*args):
        threads.setdefault("filter", []).append(threading.current_thread())
        return original_filter(*args)

    monkeypatch.setattr("app.app_model.filter_recording", record_filter)
    controller.save_recording()
    controller.load_recording()


def test_save_load_and_filtering_run_off_the_gui_thread(app, monkeypatch, tmp_path):
    controller = AppController()
    try:
        data, payload = gen_dummy_recording(0.05, 3, 4)
        model = controller.app_model
        model.update_recording(data, payload["metadata"], payload["recording_config"])
        config = FilterConfig(0.0, False, remove_dc_offset=True, gaussian_sigma_ms=0.2)
        model.update_filtered_data(
            filters_module.filter_recording(data, config, model.recording_rate_hz),
            applied_config=config,
        )
        expected = model.filtered_data_df
        threads = {}
        path = tmp_path / "threads.worm"
        _save_and_load(controller, monkeypatch, path, threads)

        main = threading.main_thread()
        assert threads["write_recording"] is not main
        assert threads["read_recording"] is not main
        assert threads["filter"] and all(thread is not main for thread in threads["filter"])
        assert model.applied_filter_config == config
        pd.testing.assert_frame_equal(model.filtered_data_df, expected)
        assert not model.unsaved_changes()
    finally:
        controller.app_view.close()
        app.processEvents()


def test_precomputed_restore_matches_the_synchronous_restore(tmp_path):
    data, payload = gen_dummy_recording(0.05, 3, 4)
    source = AppModel()
    source.update_recording(data, payload["metadata"], payload["recording_config"])
    config = FilterConfig(0.0, True, remove_dc_offset=True, gaussian_sigma_ms=0.2)
    source.update_filtered_data(
        filters_module.filter_recording(data, config, source.recording_rate_hz),
        applied_config=config,
    )
    controller_free_path = tmp_path / "sync.worm"
    from app.shared.recording_schema import FileDetails, RecordingDocument

    document = RecordingDocument.capture(
        FileDetails.current(controller_free_path),
        source.recording_metadata,
        source.recording_layout(),
        source.recording_settings(),
        len(data),
        source.recording_rate_hz,
    )
    assert data_io.write_recording(controller_free_path, data, document) is None
    raw, loaded = read_recording(controller_free_path)

    synchronous, precomputed = AppModel(), AppModel()
    synchronous.restore_recording(raw, loaded)
    filtered = AppModel.filter_loaded_recording(raw, loaded)
    changes = []
    precomputed.state_changed.connect(changes.append)
    precomputed.restore_recording(raw, loaded, filtered=filtered)

    pd.testing.assert_frame_equal(precomputed.filtered_data_df, synchronous.filtered_data_df)
    assert precomputed.applied_filter_config == synchronous.applied_filter_config == config
    assert changes == [Change.RECORDING | Change.FILTER | Change.ANALYSIS]

    # A frame that does not belong to the recording is rejected before publishing.
    wrong = filtered.iloc[:-1]
    rejected = AppModel()
    with pytest.raises(ValueError, match="timeline"):
        rejected.restore_recording(raw, loaded, filtered=wrong)
    assert rejected.raw_data_df is None


def test_filter_result_during_save_stays_unsaved():
    data, payload = gen_dummy_recording(0.05, 3, 4)
    model = AppModel()
    model.update_recording(data, payload["metadata"], payload["recording_config"])
    written = model.recording_settings()

    # A live filter job completes while the file is being written.
    config = FilterConfig(0.0, False, remove_dc_offset=True, invert_polarity=True)
    model.update_filtered_data(
        filters_module.filter_recording(data, config, model.recording_rate_hz),
        applied_config=config,
    )
    model.mark_recording_saved({}, written)
    assert model.unsaved_changes() & Change.FILTER

    model.mark_recording_saved({}, model.recording_settings())
    assert not model.unsaved_changes()


def test_recording_hardware_runs_on_the_worker(app, monkeypatch):
    from types import SimpleNamespace

    from app.feature.acquisition.protocol_config import ProtocolConfig
    from app.feature.nidaq import nidaq_controller as module
    from app.feature.nidaq.capture_plan import DeviceLimits
    from app.feature.stimulus.pulse import Pulse
    from app.feature.stimulus.stimulus_config import StimulusConfig
    from app.feature.stimulus.stimulus_generator import StimulusGenerator

    threads = []
    tasks = [MagicMock() for _ in range(3)]
    for task in tasks:
        task.__enter__.return_value = task
        task.control.side_effect = lambda *_: threads.append(threading.current_thread())
    protocol = ProtocolConfig(0, 1, [3], sample_rate_divider=4)
    tasks[1].timing.samp_clk_rate = protocol.sample_rate_hz
    tasks[2].timing.samp_clk_rate = 500_000
    monkeypatch.setattr(module, "Task", MagicMock(side_effect=tasks))
    monkeypatch.setattr(module, "AnalogMultiChannelWriter", MagicMock())
    monkeypatch.setattr(module, "AnalogMultiChannelReader", MagicMock())
    model = SimpleNamespace(
        stim_generator=StimulusGenerator(
            StimulusConfig(0.01, 3.0, [Pulse(0.1, 0.0, 0.005)], n_steps=2)
        ),
        analysis=SimpleNamespace(pin_spacing_mm=4.5),
        protocol_config=protocol,
        update_recording=MagicMock(
            side_effect=lambda *_: threads.append(("commit", threading.current_thread()))
        ),
    )
    controller = module.NidaqController(
        SimpleNamespace(device_name="Dev1", limits=DeviceLimits(250000, 250000, 0, 833333, 0)),
        model,
    )
    labels = []

    def runner(function, *args, label):
        labels.append(label)
        return run_in_background(function, *args, label=label)

    controller.run(runner)
    main = threading.main_thread()
    hardware = [t for t in threads if not isinstance(t, tuple)]
    assert hardware and all(thread is not main for thread in hardware)
    assert threads[-1] == ("commit", main)
    data = model.update_recording.call_args.args[0]
    assert list(data.columns) == ["t_(s)", "ai2_(V)"]
    np.testing.assert_array_equal(data["ai2_(V)"], 0.0)
    assert labels == ["Recording 0.02 s…"]
    assert "recorded_at" in model.update_recording.call_args.args[1]
    assert replace(protocol) == protocol


def test_filter_result_landing_while_saving_keeps_the_warning(app, monkeypatch, tmp_path):
    controller = AppController()
    try:
        data, payload = gen_dummy_recording(0.05, 3, 4)
        model = controller.app_model
        model.update_recording(data, payload["metadata"], payload["recording_config"])
        path = tmp_path / "slow.worm"
        monkeypatch.setattr(data_dialog, "show_save_dialog", lambda: str(path))
        monkeypatch.setattr(QMessageBox, "exec", lambda dialog: QMessageBox.StandardButton.Yes)
        original = data_io.write_recording

        def slow_write(*args):
            time.sleep(0.3)
            return original(*args)

        monkeypatch.setattr(data_io, "write_recording", slow_write)
        config = FilterConfig(0.0, False, remove_dc_offset=True, invert_polarity=True)
        filtered = filters_module.filter_recording(data, config, model.recording_rate_hz)
        # A live filter job started before the save completes while the file is written.
        QTimer.singleShot(
            50, lambda: model.update_filtered_data(filtered, applied_config=config)
        )
        controller.save_recording()

        assert model.applied_filter_config == config
        assert not model.has_unsaved_recording
        assert model.unsaved_changes() & Change.FILTER
        _raw, saved = read_recording(path)
        assert saved.analysis.filters != config
    finally:
        controller.app_view.close()
        app.processEvents()
