"""Identify stimulus responses inside a continuous recording."""

from dataclasses import dataclass
from functools import cached_property
from itertools import accumulate

import numpy as np
import pandas as pd

from app.feature.analysis.display_selection import display_pin_numbers
from app.feature.stimulus.stimulus_generator import StimulusGenerator
from app.shared.recorded_setup import RecordedSetup
from app.shared.recording_metadata import recording_pin_channels, stimulus_layout


@dataclass(frozen=True)
class StimulusWindow:
    """A channel-independent interval on the original recording timeline."""

    number: int
    times_s: np.ndarray
    stimulus_voltage_v: float | None
    interval: slice
    onset_s: float
    duration_s: float

    def response(self, samples: np.ndarray) -> "StimulusResponse":
        return StimulusResponse(
            self.number,
            self.times_s,
            samples[self.interval],
            self.stimulus_voltage_v,
            self.onset_s,
            self.duration_s,
        )


@dataclass
class StimulusResponse:
    """One recorded response and the peak magnitude of its sampled AO waveform."""

    number: int
    times_s: np.ndarray
    samples_v: np.ndarray
    stimulus_voltage_v: float | None
    onset_s: float | None = None
    duration_s: float | None = None

    @property
    def start_s(self) -> float:
        return float(self.times_s[0]) if self.onset_s is None else self.onset_s

    def extrema(self, window: slice = slice(None)) -> dict[str, tuple[float, float]]:
        """Return the lowest and highest finite samples inside the window."""
        samples = self.samples_v[window]
        times = self.times_s[window]
        if not samples.size:
            return {}
        finite = np.isfinite(samples)

        # Complete windows can be reduced directly without copying samples or indices.
        # NumPy argmin/argmax select the first occurrence when values are tied.
        if finite.all():
            low, high = np.argmin(samples), np.argmax(samples)
        else:
            indices = np.flatnonzero(finite)
            if not indices.size:
                return {}
            valid_samples = samples[indices]
            low = indices[np.argmin(valid_samples)]
            high = indices[np.argmax(valid_samples)]
        return {
            "min": (float(times[low]), float(samples[low])),
            "max": (float(times[high]), float(samples[high])),
        }


def stimulus_window_slice(
    times_s: np.ndarray,
    bounds_ms: tuple[float | None, float | None],
    onset_s: float | None = None,
) -> slice:
    """Find an inclusive stimulus-local window on the ordered recording clock."""
    if not times_s.size:
        return slice(0, 0)

    # Keep the original 1 ns tolerance at both boundaries. Searching the absolute
    # timestamps avoids allocating a local time array and masks for every stimulus.
    start = float(times_s[0]) if onset_s is None else onset_s
    lower, upper = bounds_ms
    first = (
        0
        if lower is None
        else int(times_s.searchsorted(start + (lower - 1e-6) / 1000, side="left"))
    )
    stop = (
        len(times_s)
        if upper is None
        else int(times_s.searchsorted(start + (upper + 1e-6) / 1000, side="right"))
    )
    return slice(first, stop)


@dataclass(frozen=True)
class RecordingLayout:
    """Channel and stimulus information shared by all views of one recording."""

    channels: tuple[str, ...]
    recorded_pins: dict[str, int]
    pin_numbers: dict[str, int]
    physical_pins: set[int]
    size: int | list[int]
    count: int
    rate: float
    setup: RecordedSetup
    error: str
    sampled_peaks: tuple[float, ...] | None = None
    stimulation_rate: float | None = None
    output_step: int | None = None
    # The recorded clock and pin spacing, which may be absent in older recordings.
    sample_rate_hz: float | None = None
    pin_spacing_mm: float | None = None

    @cached_property
    def boundaries(self) -> tuple[int, ...]:
        """Half-open scan ranges for each stimulus, including the final stop."""
        if isinstance(self.size, list):
            return tuple(accumulate(self.size, initial=0))
        return tuple(i * self.size for i in range(self.count + 1))

    @property
    def step_duration_s(self) -> float | None:
        if self.output_step and self.stimulation_rate:
            return self.output_step / self.stimulation_rate
        return None

    def onset(self, timestamps: np.ndarray, index: int) -> float:
        """A stimulus can start between two recorded samples."""
        duration = self.step_duration_s
        if duration is not None:
            return float(timestamps[0]) + index * duration
        return float(timestamps[self.boundaries[index]])

    @classmethod
    def from_recording(
        cls,
        data: pd.DataFrame | None,
        metadata: dict,
        setup: RecordedSetup | dict | None = None,
    ) -> "RecordingLayout":
        channels = ()
        if data is not None and not data.empty and "t_(s)" in data:
            channels = tuple(column for column in data if column != "t_(s)")

        mapping = recording_pin_channels(metadata)
        pins, physical = display_pin_numbers(channels, mapping)

        # Traces without stimulus boundaries can still be previewed continuously.
        size, count, rate = 0, 0, 0.0
        error = ""
        if channels and data is not None:
            try:
                size, count, rate = stimulus_layout(metadata, len(data))
            except ValueError as exc:
                error = str(exc)

        peaks = metadata.get("stimulus_peak_voltages_v")
        return cls(
            channels,
            mapping,
            pins,
            physical,
            size,
            count,
            rate,
            RecordedSetup.coerce(setup),
            error,
            tuple(peaks) if peaks is not None else None,
            metadata.get("stimulation_rate_hz"),
            metadata.get("output_samples_per_stimulus"),
            metadata.get("sample_rate_hz"),
            metadata.get("pin_spacing_mm"),
        )

    @property
    def stimulation_pair(self) -> tuple[int, int] | None:
        """Use the protocol captured with the recording, independent of later edits."""
        protocol = self.setup.protocol
        return protocol.stimulation_pair if protocol is not None else None

    @cached_property
    def pin_channels(self) -> dict[str, int]:
        """Recorded and inferred physical pins, excluding display-only IDs."""
        return {
            column: pin
            for column, pin in self.pin_numbers.items()
            if pin in self.physical_pins
        }

    @cached_property
    def ordered_channels(self) -> tuple[str, ...]:
        """Stack pins in physical order while retaining recording order for IO."""
        return tuple(sorted(self.channels, key=self.pin_numbers.__getitem__))

    @cached_property
    def voltages(self) -> tuple[float | None, ...]:
        """Prefer recorded command peaks. Fit simulations without stored peaks on demand."""
        if self.error:
            raise ValueError(self.error)
        if self.sampled_peaks is not None:
            return self.sampled_peaks
        saved = self.setup.design
        if saved is None:
            return (None,) * self.count

        generator = StimulusGenerator(saved)
        rate = self.stimulation_rate or self.rate
        if len(generator.stims) != self.count or saved.stim.n_samples(rate) != (
            self.output_step or self.size
        ):
            raise ValueError("Recorded stimulus settings do not match the recording.")

        return tuple(
            float(np.max(np.abs(waveform)))
            for waveform in generator.iter_sampled_steps(rate)
        )

    def windows(self, timestamps: np.ndarray) -> list[StimulusWindow]:
        """Split the timeline without retaining samples from an arbitrary pin."""
        windows = []
        for step, voltage in enumerate(self.voltages):
            interval = slice(self.boundaries[step], self.boundaries[step + 1])
            times = timestamps[interval]
            windows.append(
                StimulusWindow(
                    step + 1,
                    times,
                    voltage,
                    interval,
                    self.onset(timestamps, step),
                    self.step_duration_s or len(times) / self.rate,
                )
            )
        return windows

    def responses(
        self, timestamps: np.ndarray, samples: np.ndarray
    ) -> list[StimulusResponse]:
        """Pair the saved layout with the current channel's filtered samples."""
        return [window.response(samples) for window in self.windows(timestamps)]


def split_stimulus_responses(
    data: pd.DataFrame, column: str, metadata: dict, setup: RecordedSetup | dict | None
) -> list[StimulusResponse]:
    """Use recorded sample boundaries and settings, never the live designer state."""
    layout = RecordingLayout.from_recording(data, metadata, setup)
    return layout.responses(data["t_(s)"].to_numpy(), data[column].to_numpy())
