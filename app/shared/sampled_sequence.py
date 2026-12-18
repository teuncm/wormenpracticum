"""Compact sampled waveforms for the Record preview."""

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True, eq=False)
class HeldSamples:
    """Store only changes in value and the original length of one sampled step."""

    count: int
    starts: np.ndarray
    levels: np.ndarray

    @classmethod
    def from_samples(cls, samples: np.ndarray) -> "HeldSamples":
        starts = np.flatnonzero(samples[1:] != samples[:-1]) + 1
        if samples.size:
            starts = np.r_[0, starts]
        return cls(samples.size, starts, samples[starts])


@dataclass(frozen=True, eq=False)
class SampledStimulusSequence:
    """Fit the shared scale as each clipped waveform passes through once."""

    steps: tuple[HeldSamples, ...]
    rate_hz: float
    duration_s: float
    peak_v: float

    @classmethod
    def from_waveforms(
        cls, waveforms: Iterable[np.ndarray], rate_hz: float, duration_s: float
    ) -> "SampledStimulusSequence":
        steps = []
        peak = 0.0
        for waveform in waveforms:
            step = HeldSamples.from_samples(waveform)
            steps.append(step)
            # Extrema are preserved exactly by the held levels, even for narrow pulses.
            peak = max(peak, float(np.max(np.abs(step.levels), initial=0.0)))
        return cls(tuple(steps), rate_hz, duration_s, peak)
