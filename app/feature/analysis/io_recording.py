"""Identify stimulus responses inside a continuous recording."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.feature.stimulus.pulse import Pulse
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.feature.stimulus.stimulus_generator import StimulusGenerator
from app.shared.recording_metadata import stimulus_layout


@dataclass
class StimulusResponse:
    """One recorded response and the peak magnitude of its sampled AO waveform."""

    number: int
    times_s: np.ndarray
    samples_v: np.ndarray
    stimulus_voltage_v: float | None

    def extrema(
        self, window: np.ndarray | None = None
    ) -> dict[str, tuple[float, float]]:
        """Return the first finite minimum and maximum on the recording timeline."""
        samples = self.samples_v
        if not samples.size:
            return {}
        finite = np.isfinite(samples)
        if window is not None:
            finite &= window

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
            "min": (float(self.times_s[low]), float(samples[low])),
            "max": (float(self.times_s[high]), float(samples[high])),
        }


def stimulus_window_mask(
    times_s: np.ndarray,
    bounds_ms: tuple[float | None, float | None],
) -> np.ndarray:
    """Select finite timestamps inside the inclusive stimulus-local window."""
    if not times_s.size:
        return np.zeros(0, dtype=bool)
    lower_ms, upper_ms = bounds_ms
    local_ms = (times_s - times_s[0]) * 1000
    mask = np.isfinite(local_ms)
    if lower_ms is not None:
        mask &= (local_ms >= lower_ms) | np.isclose(
            local_ms, lower_ms, rtol=0, atol=1e-6
        )
    if upper_ms is not None:
        mask &= (local_ms <= upper_ms) | np.isclose(
            local_ms, upper_ms, rtol=0, atol=1e-6
        )
    return mask


def bounded_extrema(
    response: StimulusResponse,
    bounds_ms: tuple[float | None, float | None],
) -> dict[str, tuple[float, float]]:
    """Find first finite extrema within inclusive local stimulus-time bounds."""
    return response.extrema(stimulus_window_mask(response.times_s, bounds_ms))


@dataclass(frozen=True)
class StimulusPeaks:
    """The extrema measured once in a stimulus window for both IO plots."""

    response: StimulusResponse
    extrema: dict[str, tuple[float, float]]

    @property
    def amplitude_v(self) -> float | None:
        return max((abs(voltage) for _, voltage in self.extrema.values()), default=None)


@dataclass(frozen=True)
class RecordedStimulusLayout:
    """Channel-independent sample boundaries and stimulation voltages."""

    size: int
    voltages: tuple[float | None, ...]

    @classmethod
    def from_recording(
        cls, row_count: int, metadata: dict, config: dict
    ) -> "RecordedStimulusLayout":
        size, count, rate = stimulus_layout(metadata, row_count)

        if "stim_config" not in config:
            return cls(size, (None,) * count)

        saved = dict(config["stim_config"])
        saved["pulses"] = [Pulse(**pulse) for pulse in saved["pulses"]]
        generator = StimulusGenerator(StimulusConfig(**saved))
        if (
            len(generator.stims) != count
            or generator.config.stim.n_samples(rate) != size
        ):
            raise ValueError("Recorded stimulus settings do not match the recording.")

        voltages = tuple(
            float(np.max(np.abs(generator.sample_at_idx(rate, step)[0])))
            for step in range(count)
        )
        return cls(size, voltages)

    def responses(
        self, timestamps: np.ndarray, samples: np.ndarray
    ) -> list[StimulusResponse]:
        """Pair the saved layout with the current channel's filtered samples."""
        responses = []
        for step, voltage in enumerate(self.voltages):
            start = step * self.size
            end = start + self.size
            responses.append(
                StimulusResponse(
                    step + 1, timestamps[start:end], samples[start:end], voltage
                )
            )
        return responses


def split_stimulus_responses(
    data: pd.DataFrame, column: str, metadata: dict, config: dict
) -> list[StimulusResponse]:
    """Use recorded sample boundaries and settings, never the live designer state."""
    layout = RecordedStimulusLayout.from_recording(len(data), metadata, config)
    return layout.responses(data["t_(s)"].to_numpy(), data[column].to_numpy())
