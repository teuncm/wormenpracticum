"""Exercise the actual experiment writer, load operation and deferred analysis plots."""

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
from app.shared.settings_schema import decode_design, encode_design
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
        model.update_recording(raw, facts, payload["experiment_config"])
        controller.app_view.set_current_tab(speed)
        set_detection_bounds(speed, 1.234567, 15)
        speed.measurement_selector.setCurrentIndex(1)
        speed.pins_selector.setText("3, 7")
        speed.pins_selector.editingFinished.emit()
        speed.ui.stimulusComboBox.setCurrentIndex(1)
        config = FilterConfig(
            0, False, True, gaussian_sigma_ms=0.25, invert_polarity=True
        )
        filtered = filter_recording(raw, config, facts["sample_rate_hz"])
        model.update_filtered_data(filtered, applied_config=config)
        original = speed.timing_points.getData()
        assert len(original[0]) == 2

        # A preset change does not replace the filters already applied to the traces.
        model.import_state({"filter_config": vars(FilterConfig(0, False, False))})
        controller.save_experiment_data()
        result = data_io.read_experiment(path)
        assert not isinstance(result, str), result
        saved = result[1].to_dict()
        assert saved["analysis"]["filters"]["median_correction"]
        assert saved["analysis"]["detection"]["speed"]["start_ms"] == 1.234567
        assert saved["recording"]["stimulus_peak_voltages_v"] == [0.09, 0.18, 0.27]
        assert saved["protocol"]["positive_pin"] == 1
        assert saved["protocol"]["negative_pin"] == 2
        assert saved["design"]["pulses"][0]["amplitude_step_v"] == 0.1
        assert "experiment" not in saved

        model.new_experiment()
        model.analysis.set_pin_spacing(8)
        model.analysis.select("pins", "1")
        model.analysis.set_measurement("speed", Measurement.MAXIMUM)
        set_detection_bounds(speed, 0, 5)
        controller.load_experiment_data(str(path))
        controller.app_view.set_current_tab(speed)
        assert speed.measurement_selector.measurement == Measurement.MINIMUM
        assert speed._detection_region_ms == (1.234567, 15)
        assert speed.ui.stimulusComboBox.currentIndex() == 1
        assert speed.pins_selector.text() == "3, 7"
        assert model.analysis.pin_spacing_mm == 8
        assert model.recording_layout().voltages == (0.09, 0.18, 0.27)
        assert model.applied_filter_config == config
        assert controller.filter_view.filter_controls.to_config() == config
        pd.testing.assert_frame_equal(model.raw_data_df, raw)
        pd.testing.assert_frame_equal(model.filtered_data_df, filtered)
        np.testing.assert_allclose(speed.timing_points.getData(), original)
    finally:
        controller.app_view.close()
        app.processEvents()


def test_restore_filter_failure_is_atomic(tmp_path):
    path = write_dummy_recording(tmp_path / "run.worm", 0.02, 3, 4)
    result = data_io.read_experiment(path)
    assert not isinstance(result, str), result
    raw, document = result
    assert isinstance(document, RecordingDocument)
    invalid = replace(document.analysis, filters=FilterConfig(50000, False))
    model = AppModel()
    model.update_raw_data(raw.iloc[:2])
    old = model.raw_data_df
    with pytest.raises(ValueError):
        model.restore_recording(raw, replace(document, analysis=invalid))
    pd.testing.assert_frame_equal(model.raw_data_df, old)
    assert model.experiment_metadata == {}


def test_preset_design_and_recording_share_pulse_fields():
    design = AppModel().stim_config
    assert decode_design(encode_design(design)) == design
