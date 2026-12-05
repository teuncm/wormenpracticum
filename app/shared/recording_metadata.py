"""Validation for the sample layout and pin mapping saved with a recording."""

from collections.abc import Iterable
from math import isfinite

import numpy as np
import pandas as pd


def validate_sample_rate(value: object) -> float:
    """Return a positive finite clock rate in Hz."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            if isfinite(value) and value > 0:
                return float(value)
        except OverflowError:
            pass
    raise ValueError("Recorded sample rate must be positive and finite.")


def recording_sample_rate(raw: pd.DataFrame, recorded_rate: object) -> float:
    """Use the recorded clock rate or infer it from uniform CSV timestamps."""
    if recorded_rate is not None:
        return validate_sample_rate(recorded_rate)
    if "t_(s)" in raw and len(raw) >= 2:
        intervals = np.diff(raw["t_(s)"].to_numpy(dtype=float))
        interval = float(np.median(intervals))
        # CSV export rounds timestamps, so allow small differences between samples.
        if (
            interval > 0
            and np.isfinite(interval)
            and np.allclose(intervals, interval, rtol=1e-3, atol=0)
        ):
            return 1 / interval
    raise ValueError(
        "Load recording metadata or use data with evenly spaced timestamps."
    )


def recording_duration_s(sample_count: int, sample_rate_hz: object) -> float:
    """Include the time covered by the final sample in the recording duration."""
    return sample_count / validate_sample_rate(sample_rate_hz)


def recording_csv_filename(name: str) -> str:
    """Add the CSV extension to names from older recording metadata."""
    return name if name.lower().endswith(".csv") else f"{name}.csv"


def _pin_number(value: object) -> int | None:
    if type(value) is int:
        return value if value > 0 else None
    # Older pin maps can store an integral pin number as a float or string.
    if isinstance(value, (float, str)):
        try:
            number = float(value)
        except ValueError:
            return None
        if number >= 1 and number.is_integer():
            return int(number)
    return None


def recording_pin_channels(metadata: dict) -> dict[str, int]:
    """Return valid pin labels, leaving unmapped channels to the caller."""
    mapping = metadata.get("pin_channels")
    if not isinstance(mapping, dict):
        return {}
    return {
        column: pin
        for column, value in mapping.items()
        if isinstance(column, str) and column and column != "t_(s)"
        if (pin := _pin_number(value)) is not None
    }


def _validate_sample_layout(metadata: dict, row_count: int | None) -> None:
    if "sample_rate_hz" in metadata:
        validate_sample_rate(metadata["sample_rate_hz"])

    for key, minimum in (
        ("stimulus_size_samples", 1),
        ("stimulus_count", 1),
        ("sample_count", 0),
    ):
        if key in metadata and (
            type(metadata[key]) is not int or metadata[key] < minimum
        ):
            raise ValueError(f"Invalid recorded {key.replace('_', ' ')}.")

    sample_count = metadata.get("sample_count", row_count)
    if row_count is not None and sample_count != row_count:
        raise ValueError("Sample count does not match the loaded recording.")

    size = metadata.get("stimulus_size_samples")
    count = metadata.get("stimulus_count")
    if (
        size is not None
        and count is not None
        and sample_count is not None
        and size * count != sample_count
    ):
        raise ValueError("Recorded samples do not match the stimulus boundaries.")


def validate_recording_metadata(metadata: dict, row_count: int | None = None) -> None:
    """Validate supplied fields without requiring metadata for a bare recording."""
    _validate_sample_layout(metadata, row_count)
    if "pin_channels" in metadata:
        mapping = metadata["pin_channels"]
        if not isinstance(mapping, dict) or len(
            recording_pin_channels(metadata)
        ) != len(mapping):
            raise ValueError(
                "Recorded pin channels must map voltage columns to positive pin numbers."
            )


def stimulus_layout(metadata: dict, row_count: int) -> tuple[int, int, float]:
    """Return the size, count, and clock rate required to split a recording."""
    _validate_sample_layout(metadata, row_count)
    if "stimulus_size_samples" not in metadata or "stimulus_count" not in metadata:
        raise ValueError("Stimulus size and count are required.")
    if "sample_rate_hz" not in metadata:
        raise ValueError("Recorded sample rate is required.")
    return (
        metadata["stimulus_size_samples"],
        metadata["stimulus_count"],
        metadata["sample_rate_hz"],
    )


def build_recording_metadata(
    device_name: str,
    sample_rate_hz: float,
    stimulus_size_samples: int,
    stimulus_count: int,
    sample_count: int,
    *,
    recorded_pins: Iterable[int] = range(1, 17),
) -> dict:
    """Build metadata with the physical pin mapping in recording order."""
    metadata = {
        "device_name": device_name,
        "sample_rate_hz": sample_rate_hz,
        "stimulus_size_samples": stimulus_size_samples,
        "stimulus_count": stimulus_count,
        "sample_count": sample_count,
        # Keep the existing CSV names and one-based physical pin numbers.
        "pin_channels": {f"ai{pin - 1}_(V)": pin for pin in recorded_pins},
    }
    validate_recording_metadata(metadata)
    metadata["recording_duration_s"] = recording_duration_s(sample_count, sample_rate_hz)
    return metadata
