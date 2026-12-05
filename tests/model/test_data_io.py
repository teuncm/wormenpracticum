from pathlib import Path

import pandas as pd
import pytest

from app.shared import data_io
from app.shared.data_io import (
    read_data,
    read_recording_metadata,
    write_data,
    write_metadata,
)


@pytest.mark.parametrize("failed_step", ["stage_sidecar", "publish_csv"])
@pytest.mark.parametrize("has_sidecar", [False, True])
def test_save_recording_preserves_existing_pair_on_failure(
    monkeypatch, tmp_path, failed_step, has_sidecar
):
    csv = tmp_path / "recording.csv"
    sidecar = csv.with_suffix(".json")
    csv.write_text("original samples")
    if has_sidecar:
        sidecar.write_text("original metadata")

    if failed_step == "stage_sidecar":
        monkeypatch.setattr(
            data_io, "write_metadata", lambda *_args: "simulated failure"
        )
    else:
        replace = Path.replace

        def fail_csv_replace(source, target):
            if target == csv:
                raise PermissionError("simulated failure")
            return replace(source, target)

        monkeypatch.setattr(Path, "replace", fail_csv_replace)

    data = pd.DataFrame({"t_(s)": [0.0], "ai0_(V)": [0.5]})
    error = data_io.write_recording(csv, data, {"metadata": {"sample_count": 1}})

    operation = (
        "write the recording metadata JSON"
        if failed_step == "stage_sidecar"
        else "publish the recording CSV"
    )
    assert error == f"Could not {operation}. simulated failure"
    assert csv.read_text() == "original samples"
    if has_sidecar:
        assert sidecar.read_text() == "original metadata"
    else:
        assert not sidecar.exists()
    assert not list(tmp_path.glob(".recording-*"))


def test_save_load_data(tmp_path):
    """Verify that loaded data equals saved data using the data I/O functions."""
    test_df = pd.DataFrame(
        {"Timestamp (s)": [0.0, 0.001, 0.002], "Channel 1 (V)": [0.1, 0.2, 0.3]}
    )

    file_path = Path(tmp_path) / "test_data.csv"

    write_data(file_path, test_df)
    loaded_df = read_data(file_path)
    assert isinstance(loaded_df, pd.DataFrame), loaded_df

    pd.testing.assert_frame_equal(test_df, loaded_df)


@pytest.mark.parametrize(
    ("metadata", "error"),
    [
        ({"sample_rate_hz": True}, "sample rate"),
        ({"sample_rate_hz": float("inf")}, "sample rate"),
        ({"sample_count": 4.0}, "sample count"),
        ({"sample_count": 5}, "sample count"),
        ({"stimulus_size_samples": 3, "stimulus_count": 2}, "stimulus boundaries"),
        ({"pin_channels": []}, "pin channels"),
        ({"pin_channels": {"ai0_(V)": 0}}, "pin channels"),
    ],
)
def test_load_rejects_invalid_recording_metadata(tmp_path, metadata, error):
    sidecar = tmp_path / "recording.json"
    write_metadata(sidecar, {"metadata": metadata})

    result = read_recording_metadata(sidecar, row_count=4)

    assert isinstance(result, str)
    assert error in result.lower()


def test_load_accepts_legacy_sidecar_with_partial_metadata(tmp_path):
    sidecar = tmp_path / "recording.json"
    metadata = {"pin_channels": {"ai0_(V)": "1"}, "run": 3}
    stimulus = {"pulses": []}
    write_metadata(sidecar, {"metadata": metadata, "stim_config": stimulus})

    assert read_recording_metadata(sidecar, row_count=4) == (
        metadata,
        {"stim_config": stimulus},
    )
