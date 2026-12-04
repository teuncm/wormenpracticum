"""Measure propagation timing from ordered peaks in the selected stimulus."""

import numpy as np
from scipy.signal import find_peaks

from app.feature.analysis.io_recording import StimulusResponse, stimulus_window_mask

# The original MATLAB speed calculation used 3 mm per pin interval.
PIN_SPACING_MM = 3


def ordered_positive_peak(
    response: StimulusResponse,
    bounds_ms: tuple[float | None, float | None],
    order: int,
) -> tuple[float, float] | None:
    """Return the time and voltage of the requested positive local maximum."""
    if order < 1:
        return None
    samples = response.samples_v
    in_window = stimulus_window_mask(response.times_s, bounds_ms)
    finite = np.isfinite(samples) & np.isfinite(response.times_s)
    # Evaluate neighbors on the same finite run, including across a window boundary.
    # A missing sample is never treated as a valley between candidate peaks.
    edges = np.flatnonzero(np.diff(finite, prepend=False, append=False))
    for start, end in edges.reshape(-1, 2):
        peaks, _ = find_peaks(samples[start:end])
        peaks += start
        accepted = peaks[in_window[peaks] & (samples[peaks] > 0)]
        if accepted.size >= order:
            index = accepted[order - 1]
            return float(response.times_s[index]), float(samples[index])
        order -= accepted.size
    return None
