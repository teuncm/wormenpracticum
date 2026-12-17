"""Check the synthetic recording through the same file readers used by Preview."""

import numpy as np
import pandas as pd

from app.feature.analysis.recording_layout import RecordingLayout
from app.shared.data_io import read_data, read_recording_metadata
from tools.noisy_propagation import gen_noisy_propagation, write_noisy_propagation


def test_artifact_and_traveling_response(tmp_path):
    csv, sidecar = write_noisy_propagation(tmp_path / "example.csv")
    data = read_data(csv)
    assert isinstance(data, pd.DataFrame)
    result = read_recording_metadata(sidecar, row_count=len(data))
    assert not isinstance(result, str)
    metadata, config = result.metadata, result.config
    layout = RecordingLayout.from_recording(data, metadata, config)
    assert layout.physical_pins == set(range(1, 17))
    assert layout.count == 10
    assert len(layout.voltages) == layout.count
    assert metadata["data_file"] == csv.name
    assert metadata["metadata_file"] == sidecar.name

    # Average repeats to separate the reproducible waveform from broadband noise.
    trials = data.iloc[:, 1:].to_numpy().reshape(layout.count, layout.size, 16)
    baseline = trials[:, 180:, :].mean(axis=(0, 1))
    assert np.all(np.abs(baseline) > 0.0005)
    assert np.all(trials[:, 180:, :].std(axis=0).mean(axis=0) > 0.0005)
    average = trials.mean(axis=0) - baseline
    artifact = average[:35]
    peaks = np.argmax(np.abs(artifact), axis=0)
    assert np.ptp(peaks) <= 1
    amplitudes = artifact[peaks, np.arange(16)]
    assert amplitudes[0] > 0.14 and amplitudes[1] < -0.14
    assert np.all(np.diff(np.abs(amplitudes[1:])) < 0)

    response = average[40:160]
    assert np.all(response.max(axis=0) > 0.003)
    assert np.all(response.min(axis=0) < -0.003)
    assert np.all(np.diff(response.argmax(axis=0)) > 0)
    assert np.all(np.diff(response.argmin(axis=0)) > 0)


def test_noise_is_reproducible():
    first, _ = gen_noisy_propagation(seed=5, stimulus_count=2)
    same, _ = gen_noisy_propagation(seed=5, stimulus_count=2)
    other, _ = gen_noisy_propagation(seed=6, stimulus_count=2)
    pd.testing.assert_frame_equal(first, same)
    assert not first.equals(other)


def test_high_noise_response_starts_at_both_stimulation_pins():
    original, _ = gen_noisy_propagation()
    noisy, payload = gen_noisy_propagation(high_noise=True)
    metadata = payload["metadata"]
    onset = metadata["simulation"]["artifact_onset_sample"]
    starts = metadata["propagation"]["start_sample_by_pin"]
    assert starts[:2] == [onset, onset]
    assert np.all(np.diff(starts[1:]) == 5)

    # Opposite artifacts cancel in the pair average, exposing the shared wave.
    trials = noisy.iloc[:, 1:].to_numpy().reshape(10, 312, 16)
    pair = trials[:, :, :2].mean(axis=(0, 2))
    assert pair[onset + 8] - pair[onset + 23] > 0.008

    baseline = trials[:, 180:, :].std(axis=0).mean()
    reference = original.iloc[:, 1:].to_numpy().reshape(10, 312, 16)
    assert baseline > 2 * reference[:, 180:, :].std(axis=0).mean()
