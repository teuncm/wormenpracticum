import json
from pathlib import Path
from zipfile import ZipFile

import pandas as pd
import pytest

from app.shared import data_io
from tools.worm_recording_gen import write_dummy_recording


@pytest.mark.parametrize("failed_step", ["samples", "publish"])
@pytest.mark.parametrize("existing", [False, True])
def test_failed_save_preserves_previous_experiment(
    monkeypatch, tmp_path, failed_step, existing
):
    original = write_dummy_recording(tmp_path / "source.worm", 0.01, 2, 4)
    experiment = data_io.read_experiment(original)
    assert not isinstance(experiment, str)
    target = tmp_path / "result.worm"
    if existing:
        target.write_bytes(b"previous contents")

    def fail(*args):
        raise PermissionError("simulated failure")

    if failed_step == "samples":
        monkeypatch.setattr(data_io, "_write_samples", fail)
    else:
        monkeypatch.setattr(Path, "replace", fail)

    assert data_io.write_experiment(target, *experiment) == "simulated failure"
    assert not list(tmp_path.glob("*.tmp"))
    if existing:
        assert target.read_bytes() == b"previous contents"
    else:
        assert not target.exists()


def test_experiment_can_be_renamed_and_exported(tmp_path):
    original = write_dummy_recording(tmp_path / "test.worm", 0.01, 2, 4)
    path = original.rename(tmp_path / "renamed.WORM")
    result = data_io.read_experiment(path)
    assert not isinstance(result, str), result
    raw, document = result
    assert document.file.data_file == "test.csv"
    export = tmp_path / "export.csv"
    assert data_io.export_raw_csv(export, raw) is None
    pd.testing.assert_frame_equal(pd.read_csv(export), raw)
    assert isinstance(data_io.read_experiment(export), str)
    assert data_io.export_raw_csv(path, raw)
    assert not isinstance(data_io.read_experiment(path), str)


def _read_invalid_document(tmp_path, document):
    path = tmp_path / "recording.worm"
    with ZipFile(path, "w") as archive:
        archive.writestr("recording.json", json.dumps(document))
        archive.writestr("recording.csv", "t_(s),ai0_(V)\n0.0,1.0\n")
    return data_io.read_experiment(path)


@pytest.mark.parametrize(
    ("issue", "error"),
    [
        ("wrong_rows", "Sample count"),
        ("wrong_pin", "pin mapping"),
        ("wrong_clock", "sample rate"),
        ("wrong_name", "different files"),
        ("extra_member", "one CSV"),
    ],
)
def test_experiment_rejects_mismatched_contents(tmp_path, issue, error):
    path = write_dummy_recording(tmp_path / "test.worm", 0.01, 2, 4)
    with ZipFile(path) as archive:
        metadata = json.loads(archive.read("test.json"))
        raw = archive.read("test.csv")

    if issue == "wrong_rows":
        raw = b"\n".join(raw.splitlines()[:-1])
    elif issue == "wrong_pin":
        raw = raw.replace(b"ai0_(V)", b"other")
    elif issue == "wrong_clock":
        metadata["recording"]["sample_rate_hz"] *= 2
        metadata["recording"]["duration_s"] /= 2
    elif issue == "wrong_name":
        metadata["file"]["data_file"] = "other.csv"

    with ZipFile(path, "w") as archive:
        archive.writestr("test.csv", raw)
        archive.writestr("test.json", json.dumps(metadata))
        if issue == "extra_member":
            archive.writestr("other.csv", raw)

    result = data_io.read_experiment(path)
    assert isinstance(result, str)
    assert error in result


@pytest.mark.parametrize(
    ("metadata", "error"),
    [
        ({"sample_rate_hz": True}, "sample rate"),
        ({"sample_rate_hz": float("inf")}, "sample rate"),
        ({"total_samples": 4.0}, "total samples"),
        ({"samples_per_stimulus": 3, "stimulus_count": 2}, "stimulus boundaries"),
        ({"column_to_pin": []}, "pin channels"),
        ({"column_to_pin": {"a": 1, "b": 1}}, "only map"),
        ({"pin_spacing_mm": 0}, "pin spacing"),
        (
            {
                "stimulus_peak_voltages_v": [0.1],
                "stimulus_count": 2,
                "samples_per_stimulus": 2,
            },
            "peak voltage",
        ),
        ({"column_to_pin": {"ai0_(V)": 0}}, "pin channels"),
    ],
)
def test_load_rejects_invalid_recording_metadata(tmp_path, metadata, error):
    result = _read_invalid_document(
        tmp_path, {"schema_version": 1, "recording": {"total_samples": 4, **metadata}}
    )

    assert isinstance(result, str)
    assert error in result.lower()


@pytest.mark.parametrize(
    "document", [{"metadata": {}}, {"schema_version": 2}, {"schema_version": True}]
)
def test_load_rejects_unknown_schema(tmp_path, document):
    result = _read_invalid_document(tmp_path, document)
    assert isinstance(result, str)
    assert "schema version" in result
