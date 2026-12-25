"""Exercise the actual recording writer, load operation and deferred analysis plots."""

import os
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from app.app_controller import AppController
from app.app_model import AppModel
from app.feature.analysis.stimulus_peaks import Measurement
from app.feature.filter.filter_config import FilterConfig
from app.feature.filter.filters import filter_recording
from app.shared import data_dialog, data_io
from app.shared.recording_schema import RecordingDocument
from app.shared.settings_schema import (
    decode_design,
    decode_protocol,
    encode_design,
    encode_protocol,
)
from tools.worm_recording_gen import gen_dummy_recording, write_dummy_recording


def test_analysis_round_trip(tmp_path, monkeypatch, set_detection_bounds):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / "run.worm"
    monkeypatch.setattr(data_dialog, "show_save_dialog", lambda: str(path))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.StandardButton.Ok)
    controller = AppController()
    model = controller.app_model
    speed = controller.analyze_speed_view
    raw, payload = gen_dummy_recording(0.02, 3, 4)
    facts = payload["metadata"] | {
        "pin_spacing_mm": 4.25,
        "stimulus_peak_voltages_v": [0.09, 0.18, 0.27],
    }
    try:
        model.update_recording(raw, facts, payload["recording_config"])
        controller.app_view.set_current_tab(speed)
        set_detection_bounds(speed, 1.234567, 15)
        speed.measurement_selector.setCurrentIndex(1)
        speed.measurement_selector.threshold_enabled.click()
        speed.measurement_selector.threshold_spin.setValue(0.02)
        speed.pins_selector.setText("3, 7")
        speed.pins_selector.editingFinished.emit()
        speed.ui.stimulusComboBox.setCurrentIndex(1)
        model.analysis.select("stimuli", "1-3")
        model.analysis.select("pins", "7")
        model.analysis.select("pins", "3, 7")
        config = FilterConfig(
            0, False, True, gaussian_sigma_ms=0.25, invert_polarity=True, subtract_smoothed=True
        )
        filtered = filter_recording(raw, config, facts["sample_rate_hz"])
        model.update_filtered_data(filtered, applied_config=config)
        original = speed.timing_points.getData()
        assert len(original[0]) == 2

        # A preset change does not replace the filters already applied to the traces.
        model.import_state({"filter_config": vars(FilterConfig(0, False, False))})
        controller.save_recording()
        result = data_io.read_recording(path)
        assert not isinstance(result, str), result
        saved = result[1].to_dict()
        assert saved["analysis"]["focused_stimulus"] == 2
        assert saved["analysis"]["focused_pin"] == 7
        assert saved["analysis"]["filters"]["median_correction"]
        assert saved["analysis"]["filters"]["subtract_smoothed"]
        assert saved["analysis"]["detection"]["speed"]["start_ms"] == 1.234567
        assert saved["recording"]["stimulus_peak_voltages_v"] == [0.09, 0.18, 0.27]
        assert saved["protocol"]["positive_pin"] == 1
        assert saved["protocol"]["negative_pin"] == 2
        assert saved["design"]["pulses"][0]["amplitude_step_v"] == 0.1
        assert "experiment" not in saved

        model.analysis.set_option("grid", True)
        model.analysis.set_zoom_position(25)
        model.new_recording()
        assert model.analysis.options["grid"]
        assert model.analysis.zoom_position == 25
        assert model.analysis.selection == {"pins": "", "stimuli": ""}
        assert model.analysis.bounds("speed") == (None, None)
        assert model.analysis.measurement("speed") == Measurement.MAXIMUM
        model.analysis.set_pin_spacing(8)
        model.analysis.select("pins", "1")
        model.analysis.set_measurement("speed", Measurement.MAXIMUM)
        set_detection_bounds(speed, 0, 5)
        controller.load_recording(str(path))
        controller.app_view.set_current_tab(speed)
        assert speed.measurement_selector.measurement == Measurement.MINIMUM
        assert speed.measurement_selector.threshold_v == 0.02
        assert controller.analyze_io_view.measurement_selector.threshold_v is None
        assert speed.region_editor.bounds_ms == (1.234567, 15)
        assert speed.ui.stimulusComboBox.currentIndex() == 1
        assert speed.pins_selector.text() == "3, 7"
        assert model.analysis.pin_spacing_mm == 8
        assert model.recording_layout().voltages == (0.09, 0.18, 0.27)
        assert model.applied_filter_config == config
        assert controller.filter_view.filter_controls.to_config() == config
        pd.testing.assert_frame_equal(model.raw_data_df, raw)
        pd.testing.assert_frame_equal(model.filtered_data_df, filtered)
        np.testing.assert_allclose(speed.timing_points.getData(), original)
        for tab in (controller.analyze_io_view, controller.analyze_tetanus_view):
            controller.app_view.set_current_tab(tab)
            assert tab.selected_pin == 7
        assert not model.unsaved_changes()
    finally:
        controller.app_view.close()
        app.processEvents()


def test_older_recording_resolves_focus_without_using_previous_dropdowns(tmp_path):
    path = write_dummy_recording(tmp_path / "run.worm", 0.02, 3, 4)
    result = data_io.read_recording(path)
    assert not isinstance(result, str)
    raw, document = result
    payload = document.to_dict()
    analysis = payload["analysis"]
    analysis.pop("focused_pin")
    analysis.pop("focused_stimulus")
    analysis.update(pins="4,7", stimuli="2,3")

    model = AppModel()
    model.restore_recording(raw, document)
    model.analysis.select("pins", "7")
    model.analysis.select("stimuli", "3")
    model.restore_recording(raw, RecordingDocument.from_dict(payload))
    assert model.analysis.focus("pins") == 4
    assert model.analysis.focus("stimuli") == 2
    assert not model.unsaved_changes()


def test_restore_filter_failure_is_atomic(tmp_path):
    path = write_dummy_recording(tmp_path / "run.worm", 0.02, 3, 4)
    result = data_io.read_recording(path)
    assert not isinstance(result, str), result
    raw, document = result
    assert isinstance(document, RecordingDocument)
    invalid = replace(document.analysis, filters=FilterConfig(50000, False))
    model = AppModel()
    model.update_recording(raw.iloc[:2])
    old = model.raw_data_df
    with pytest.raises(ValueError):
        model.restore_recording(raw, replace(document, analysis=invalid))
    pd.testing.assert_frame_equal(model.raw_data_df, old)
    assert model.recording_metadata == {}


def test_zero_voltage_mode_round_trip_and_default():
    protocol = replace(AppModel().protocol_config, hold_negative_at_zero=True)
    saved = encode_protocol(protocol)
    assert decode_protocol(saved) == protocol

    del saved["hold_negative_at_zero"]
    assert not decode_protocol(saved).hold_negative_at_zero


def test_preset_design_and_recording_share_pulse_fields():
    design = AppModel().stim_config
    assert decode_design(encode_design(design)) == design

@pytest.mark.parametrize(
    "invalid", [{"negative_pin": 1}, {"positive_pin": [1, 1]}, {"recording_pins": [2, 2]}]
)
def test_protocol_rejects_repeated_pins_within_each_group(invalid):
    protocol = {
        "positive_pin": 1, "negative_pin": 2,
        "recording_pins": [1, 2], "sample_rate_divider": 1,
    }
    assert decode_protocol(protocol).selected_pins == [1, 2]
    with pytest.raises(ValueError, match="only once"):
        decode_protocol(protocol | invalid)
