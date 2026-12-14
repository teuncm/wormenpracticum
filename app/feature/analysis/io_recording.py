"""Measurements used by both plots in IO analysis."""

from dataclasses import dataclass

from app.feature.analysis.recording_layout import StimulusResponse, stimulus_window_mask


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
