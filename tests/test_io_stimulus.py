"""Verify the synthetic IO sweep against the recording analysis path."""

import numpy as np
import pandas as pd
import pytest

from app.feature.analysis.recording_layout import split_stimulus_responses
from app.feature.analysis.stimulus_peaks import bounded_extrema
from app.feature.stimulus.signal import quantize_time_point
from app.shared import data_io
from tools.io_stimulus import gen_io_recording, write_io_recording
from tools.propagation_data_gen import gen_propagation_recording


@pytest.mark.parametrize(
    ("count", "divider", "delay_s"), [(10, 1, 0.001), (9, 2, 0.0015)]
)
def test_io_sweep_aligns_biphasic_artifacts_and_delays_responses(
    count, divider, delay_s
):
    options = {"stimulus_count": count, "sample_rate_divider": divider}
    original, _ = gen_propagation_recording(**options)
    data, payload = gen_io_recording(response_delay_s=delay_s, **options)
    metadata = payload["metadata"]
    size = metadata["samples_per_stimulus"]
    silent_count = count // 2
    propagation = metadata["propagation"]
    artifact = metadata["stimulation_artifact"]
    start = artifact["start_sample"]
    end = artifact["end_sample_exclusive"]
    delay = metadata["io_stimulus"]["response_delay_samples"]
    rate = metadata["sample_rate_hz"]
    assert delay == quantize_time_point(delay_s, rate)
    pulse = payload["experiment_config"]["stim_config"]["pulses"][0]
    assert not pulse["is_monophasic"]
    assert quantize_time_point(pulse["start_s"], rate) == start
    assert quantize_time_point(pulse["dur_s"], rate) == end - start

    for wire, column in enumerate(metadata["column_to_pin"]):
        onset = propagation["start_sample"] + wire * propagation["wire_delay_samples"]
        trials = data[column].to_numpy().reshape(count, size)
        original_trials = original[column].to_numpy().reshape(count, size)
        assert onset - end == delay + wire * propagation["wire_delay_samples"]
        np.testing.assert_array_equal(trials[:, :start], 0)
        transient = trials[:, start:end]
        np.testing.assert_allclose(transient[:, : (end - start) // 2].max(axis=1), 0.05)
        np.testing.assert_allclose(
            transient[:, (end - start) // 2 :].min(axis=1), -0.05
        )
        np.testing.assert_array_equal(trials[:silent_count, end:], 0)
        np.testing.assert_array_equal(trials[:, end:onset], 0)
        np.testing.assert_array_equal(
            trials[silent_count:, onset:], original_trials[silent_count:, onset:]
        )
        assert trials[silent_count, onset:].min() == pytest.approx(-0.005)

    assert metadata["io_stimulus"]["first_response_stimulus"] == silent_count + 1


def test_saved_io_sweep_gives_a_threshold_of_point_six_volts(tmp_path):
    csv_path, json_path = write_io_recording(tmp_path / "io_stimulus.csv")
    data = data_io.read_data(csv_path)
    assert isinstance(data, pd.DataFrame), data
    recording = data_io.read_recording_metadata(json_path, row_count=len(data))
    assert not isinstance(recording, str), recording
    metadata, config = recording.metadata, recording.config

    responses = split_stimulus_responses(data, "ai0_(V)", metadata, config)
    voltages = [response.stimulus_voltage_v for response in responses]
    assert all(voltage is not None for voltage in voltages)
    np.testing.assert_allclose(
        np.asarray(voltages, dtype=float), np.linspace(0.1, 1, 10)
    )

    peaks = [
        max(abs(value) for _, value in bounded_extrema(response, (3, 5)).values())
        for response in responses
    ]
    np.testing.assert_allclose(peaks, [0.0] * 5 + [0.005] * 5)
    threshold = next(
        voltage for voltage, peak in zip(voltages, peaks, strict=True) if peak >= 0.0025
    )
    assert threshold == pytest.approx(0.6)
    assert threshold == pytest.approx(metadata["simulation"]["io_stimulus"]["threshold_voltage_v"])
