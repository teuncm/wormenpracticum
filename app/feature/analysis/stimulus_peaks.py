"""Bounded measurements shared by the analysis plots."""

from dataclasses import dataclass
from enum import StrEnum
from math import isclose

from app.feature.analysis.recording_layout import (
    StimulusResponse,
    stimulus_window_slice,
)


class Measurement(StrEnum):
    MAXIMUM = "Maximum"
    MINIMUM = "Minimum"
    ABSOLUTE = "Maximum absolute"
    PEAK_TO_PEAK = "Peak-to-peak"

    def passes_threshold(self, voltage_v: float, threshold_v: float | None) -> bool:
        """Compare secondary plot values without changing the trace extrema."""
        if threshold_v is None:
            return True

        # A peak-to-peak subtraction can put an equal value one rounding error over the limit.
        if isclose(voltage_v, threshold_v, rel_tol=1e-14):
            return False
        if self is Measurement.MINIMUM:
            return voltage_v < threshold_v
        return voltage_v > threshold_v

    def measure(
        self, extrema: dict[str, tuple[float, float]]
    ) -> tuple[float, float] | None:
        """Return the representative time and voltage from the cached extrema."""
        if not extrema:
            return None

        low, high = extrema["min"], extrema["max"]
        if self is Measurement.MAXIMUM:
            return high
        if self is Measurement.MINIMUM:
            return low
        if self is Measurement.ABSOLUTE:
            # Equal magnitudes use the earlier sample, independent of polarity.
            time, voltage = max((low, high), key=lambda point: (abs(point[1]), -point[0]))
            return time, abs(voltage)

        # Speed uses the midpoint in time. IO and Tetanus use the voltage span.
        return (low[0] + high[0]) / 2, high[1] - low[1]


def bounded_extrema(
    response: StimulusResponse,
    bounds_ms: tuple[float | None, float | None],
) -> dict[str, tuple[float, float]]:
    """Find the lowest and highest finite samples within inclusive local bounds."""
    return response.extrema(stimulus_window_slice(response.times_s, bounds_ms, response.onset_s))


@dataclass(frozen=True)
class StimulusPeaks:
    """The extrema measured once per stimulus for the trace and response plots."""

    response: StimulusResponse
    extrema: dict[str, tuple[float, float]]

