"""Validation for the sample layout and pin mapping saved with a recording."""

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime
from math import isclose, isfinite

import numpy as np
import pandas as pd

from app.shared.settings_schema import number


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


def recording_pin_channels(metadata: dict) -> dict[str, int]:
    """Return valid pin labels, leaving unmapped channels to the caller."""
    mapping = metadata.get("column_to_pin")
    if not isinstance(mapping, dict):
        return {}
    return {
        column: value
        for column, value in mapping.items()
        if isinstance(column, str) and column and column != "t_(s)"
        if type(value) is int and 1 <= value <= 16
    }


def _validate_sample_layout(metadata: dict, row_count: int | None) -> None:
    if "sample_rate_hz" in metadata:
        validate_sample_rate(metadata["sample_rate_hz"])

    for key, minimum in (
        ("samples_per_stimulus", 1),
        ("stimulus_count", 1),
        ("total_samples", 0),
    ):
        if key in metadata and (
            type(metadata[key]) is not int or metadata[key] < minimum
        ):
            raise ValueError(f"Invalid recorded {key.replace('_', ' ')}.")

    sample_count = metadata.get("total_samples", row_count)
    if row_count is not None and sample_count != row_count:
        raise ValueError("Sample count does not match the loaded recording.")

    size = metadata.get("samples_per_stimulus")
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
    if "column_to_pin" in metadata:
        mapping = metadata["column_to_pin"]
        if not isinstance(mapping, dict) or len(
            recording_pin_channels(metadata)
        ) != len(mapping):
            raise ValueError(
                "Recorded pin channels must map voltage columns to physical pins 1 to 16."
            )
        if len(set(mapping.values())) != len(mapping):
            raise ValueError("Each recorded pin can only map to one column.")


def stimulus_layout(metadata: dict, row_count: int) -> tuple[int, int, float]:
    """Return the size, count, and clock rate required to split a recording."""
    _validate_sample_layout(metadata, row_count)
    if "samples_per_stimulus" not in metadata or "stimulus_count" not in metadata:
        raise ValueError("Stimulus size and count are required.")
    if "sample_rate_hz" not in metadata:
        raise ValueError("Recorded sample rate is required.")
    return (
        metadata["samples_per_stimulus"],
        metadata["stimulus_count"],
        metadata["sample_rate_hz"],
    )


@dataclass(frozen=True)
class RecordingMetadata:
    """Physical recording facts. Historical recordings can lack timing or stimulus information."""

    total_samples: int
    recorded_at: str | None = None
    device_name: str | None = None
    sample_rate_hz: float | None = None
    duration_s: float | None = None
    samples_per_stimulus: int | None = None
    stimulus_count: int | None = None
    pin_spacing_mm: float | None = None
    column_to_pin: dict[str, int] | None = None
    stimulus_peak_voltages_v: list[float] | None = None

    def validate_frame(self, data: pd.DataFrame) -> None:
        """Check the recorded channel mapping and sample count against the table."""
        if data.empty or len(data.columns) < 2 or "t_(s)" not in data:
            raise ValueError("Expected timestamps and at least one recorded channel.")
        if len(data) != self.total_samples:
            raise ValueError("Sample count does not match the loaded recording.")
        if not set(self.column_to_pin or {}).issubset(data.columns):
            raise ValueError("The pin mapping refers to missing CSV columns.")

    def to_dict(self) -> dict:
        return {
            key: value
            for key, value in asdict(self).items()
            if value is not None or key == "recorded_at"
        }

    def __post_init__(self):
        if type(self.total_samples) is not int or self.total_samples < 0:
            raise ValueError("Invalid recorded total samples.")
        validate_recording_metadata(self.to_dict())
        if (self.samples_per_stimulus is None) != (self.stimulus_count is None):
            raise ValueError("Provide both samples per stimulus and stimulus count.")
        if self.recorded_at is not None:
            datetime.fromisoformat(self.recorded_at)
        if self.device_name is not None and not isinstance(self.device_name, str):
            raise ValueError("Invalid device name.")
        if (
            self.pin_spacing_mm is not None
            and number(self.pin_spacing_mm, "Pin spacing") <= 0
        ):
            raise ValueError("Pin spacing must be positive.")
        if self.duration_s is not None:
            duration = number(self.duration_s, "Recording duration", minimum=0)
            if self.sample_rate_hz is None or not isclose(
                duration, self.total_samples / self.sample_rate_hz
            ):
                raise ValueError(
                    "Recording duration does not match the sample count and rate."
                )
        peaks = self.stimulus_peak_voltages_v
        if peaks is not None:
            if not isinstance(peaks, list) or len(peaks) != self.stimulus_count:
                raise ValueError("Expected one peak voltage per stimulus.")
            for peak in peaks:
                number(peak, "Stimulus peak voltage", minimum=0)


def build_recording_metadata(
    device_name: str,
    sample_rate_hz: float,
    samples_per_stimulus: int,
    stimulus_count: int,
    total_samples: int,
    *,
    recorded_pins: Iterable[int] = range(1, 17),
) -> dict:
    """Build metadata with the physical pin mapping in recording order."""
    return RecordingMetadata(
        device_name=device_name,
        sample_rate_hz=sample_rate_hz,
        samples_per_stimulus=samples_per_stimulus,
        stimulus_count=stimulus_count,
        total_samples=total_samples,
        duration_s=recording_duration_s(total_samples, sample_rate_hz),
        column_to_pin={f"ai{pin - 1}_(V)": pin for pin in recorded_pins},
    ).to_dict()
