"""Exercise synthetic recordings against the real CSV/JSON load and save paths."""

import os
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from app.app_controller import AppController
from app.feature.stimulus.pulse import Pulse
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.feature.stimulus.stimulus_generator import StimulusGenerator
from app.shared import data_dialog, data_io
from app.shared.recorded_setup import RecordedSetup
from tools.worm_recording_gen import gen_dummy_recording, write_dummy_recording


@pytest.mark.parametrize("stimulus_count", [1, 3, 10])
@pytest.mark.parametrize("divider", [1, 4, 1024])
def test_generated_recording_layout_and_stimulus_boundaries(stimulus_count, divider):
    data, payload = gen_dummy_recording(0.5137, stimulus_count, divider)
    metadata = payload["metadata"]
    size = metadata["samples_per_stimulus"]
    rate = 15600 / divider
    assert size == int(0.5137 * rate)
    assert data.shape == (size * stimulus_count, 17)
    assert list(data.columns) == ["t_(s)", *[f"ai{i}_(V)" for i in range(16)]]
    assert metadata["total_samples"] == len(data)
    assert metadata["column_to_pin"] == {f"ai{i}_(V)": i + 1 for i in range(16)}
    np.testing.assert_array_equal(data["t_(s)"], np.arange(len(data)) / rate)
    assert np.isfinite(data.to_numpy()).all()

    # Every pin's next stimulus occupies the next rows, with stepped amplitude.
    for pin in range(16):
        first = data[f"ai{pin}_(V)"].to_numpy()[:size]
        assert np.any(first != 0)
        for step in range(stimulus_count):
            actual = data[f"ai{pin}_(V)"].to_numpy()[step * size : (step + 1) * size]
            np.testing.assert_allclose(actual, first * (step + 1), atol=1e-14)

    # The stored stimulus settings reconstruct exactly the same sample timeline.
    config = dict(payload["recording_config"]["stim_config"])
    config["pulses"] = [Pulse(**pulse) for pulse in config["pulses"]]
    generator = StimulusGenerator(StimulusConfig(**config))
    waveform, times = generator.sample_all(rate)
    assert len(waveform) == len(data)
    np.testing.assert_array_equal(times, data["t_(s)"])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"duration_s": 0},
        {"duration_s": -1},
        {"duration_s": float("nan")},
        {"duration_s": float("inf")},
        {"duration_s": 1e-10},
        {"stimulus_count": 0},
        {"stimulus_count": -1},
        {"stimulus_count": 1.5},
        {"sample_rate_divider": 3},
        {"sample_rate_divider": 0},
    ],
)
def test_invalid_recording_parameters(kwargs):
    with pytest.raises(ValueError):
        gen_dummy_recording(**kwargs)


def test_generated_recording_load_and_resave(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    path = write_dummy_recording(tmp_path / "input" / "synthetic.worm", 0.01, 3, 4)
    result = data_io.read_recording(path)
    assert not isinstance(result, str), result
    expected_data, document = result
    expected_payload = document.to_dict()
    assert document.file.data_file == "synthetic.csv"
    assert document.file.saved_at and document.file.saved_by

    monkeypatch.setattr(data_dialog, "show_load_dialog", lambda: str(path))
    monkeypatch.setattr(
        QMessageBox, "exec", lambda dialog: QMessageBox.StandardButton.Ok
    )
    controller = AppController()
    try:
        controller.load_recording()
        assert controller.app_model.raw_data_df is not None
        pd.testing.assert_frame_equal(controller.app_model.raw_data_df, expected_data)
        assert controller.app_model.recording_metadata == document.metadata | {"recording_file": path.name}
        assert controller.app_model.recording_setup == RecordedSetup.coerce(document.setup)
        controller.app_model.update_stim_config(StimulusConfig(0.2, 3.0, [], n_steps=7))
        output_path = tmp_path / "resaved.worm"
        monkeypatch.setattr(data_dialog, "show_save_dialog", lambda: str(output_path))
        controller.save_recording()
        saved_result = data_io.read_recording(output_path)
        assert not isinstance(saved_result, str), saved_result
        saved_data, saved_document = saved_result
        pd.testing.assert_frame_equal(saved_data, expected_data)
        saved = saved_document.to_dict()
        for section in ("recording", "design", "protocol", "simulation", "analysis"):
            assert saved[section] == expected_payload[section]
        assert saved["file"]["data_file"] == "resaved.csv"
        assert saved["file"]["metadata_file"] == "resaved.json"
    finally:
        controller.app_view.deleteLater()
        app.processEvents()


def test_csv_precision_round_trip(tmp_path):
    expected, _ = gen_dummy_recording(0.05, 4, 1)
    path = write_dummy_recording(tmp_path / "precision.worm", 0.05, 4, 1)
    result = data_io.read_recording(path)
    assert not isinstance(result, str), result
    actual, document = result
    np.testing.assert_allclose(
        actual.to_numpy(), expected.to_numpy(), rtol=1e-8, atol=1e-10
    )
    assert document.recording.total_samples == len(actual)


def test_generator_cli(tmp_path):
    output_path = tmp_path / "cli.worm"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "tools.worm_recording_gen",
            "--output",
            str(output_path),
            "--duration",
            "0.02",
            "--stimuli",
            "2",
            "--divider",
            "4",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Wrote" in result.stdout
    recording = data_io.read_recording(output_path)
    assert not isinstance(recording, str), recording
    data, document = recording
    assert data.shape == (156, 17)
    assert document.recording.stimulus_count == 2
