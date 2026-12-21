from collections.abc import Iterator
from dataclasses import dataclass, field

import numpy as np

import app.feature.stimulus.signal as sgn
from app.feature.stimulus.stimulus import Stimulus
from app.feature.stimulus.stimulus_config import StimulusConfig


@dataclass(frozen=True)
class StimulusGenerator:
    """Expand the stimulus design into a sequence of steps that can be sampled."""

    config: StimulusConfig
    stims: tuple[Stimulus, ...] = field(init=False)

    def __post_init__(self) -> None:
        # Immutable steps can share the design without copying or mutating it.
        steps = []
        stimulus = self.config.stim
        for index in range(self.config.n_steps):
            if index:
                stimulus = stimulus.next_step()
            steps.append(stimulus)

        object.__setattr__(self, "stims", tuple(steps))

    def v_bounds(self) -> tuple[float, float]:
        """Voltage bounds of the stimulus generator."""
        v_mins = []
        v_maxs = []

        for stim in self.stims:
            for pulse in stim.pulses:
                v_min, v_max = pulse.v_bounds()
                v_mins.append(v_min)
                v_maxs.append(v_max)

        return min(v_mins, default=0.0), max(v_maxs, default=0.0)

    def t_bounds(self, sr_hz: float) -> tuple[float, float]:
        """Time bounds of the stimulus generator."""
        return self.config.stim.t_bounds(sr_hz=sr_hz)

    def sample_at_idx(
        self, sr_hz: float, stim_idx: int, pulse_idx: int = -1
    ) -> tuple[np.ndarray, np.ndarray]:
        """Return clipped voltage samples and their times for a stimulus or pulse.

        Args:
            sr_hz: Sample rate in Hz.
            stim_idx: Zero-based stimulus index.
            pulse_idx: Zero-based pulse index, or -1 for the whole stimulus.
        """
        if pulse_idx >= len(self.config.stim.pulses):
            raise ValueError("Pulse index out of range.")
        if stim_idx >= self.config.n_steps:
            raise ValueError("Stimulus index out of range.")

        stim = self.stims[stim_idx]

        if pulse_idx == -1:
            samples_stim = self.clip_samples(stim.sample(sr_hz=sr_hz))
            timeframe_stim = sgn.get_time_frame_s(len(samples_stim), sr_hz)
            return samples_stim, timeframe_stim

        pulse = stim.pulses[pulse_idx]
        pulse_start_idx, stim_start_idx, n_overlap = stim.pulse_overlap(pulse, sr_hz)

        # Keep the pulse's original phase boundaries when trimming it to the stimulus.
        samples_pulse = self.clip_samples(pulse.sample(sr_hz=sr_hz))
        timeframe_pulse = sgn.get_time_frame_s(
            n_overlap, sr_hz, sample_offset=stim_start_idx
        )

        samples_pulse = samples_pulse[pulse_start_idx : pulse_start_idx + n_overlap]

        return samples_pulse, timeframe_pulse

    def clip_samples(self, samples: np.ndarray) -> np.ndarray:
        """Clip the samples to the voltage limits set in the stimulus config."""
        return np.clip(samples, -self.config.limit_v, self.config.limit_v)

    def sampled_peak_v(self, sr_hz: float) -> float:
        """Return the largest output magnitude across the sampled sequence."""
        limit = self.config.limit_v
        peak = 0.0
        for stimulus in self.stims:
            samples = stimulus.sample(sr_hz)
            peak = max(
                peak, -float(samples.min(initial=0.0)), float(samples.max(initial=0.0))
            )
            # Once clipping determines the peak, later stimuli cannot raise it.
            if peak >= limit:
                return limit

        return peak

    def sample_all(self, sr_hz: float) -> tuple[np.ndarray, np.ndarray]:
        """Concatenate all clipped stimuli with one continuous time axis."""
        if not self.stims:
            raise ValueError("At least one stimulus is required.")
        samples = np.concatenate(list(self.iter_sampled_steps(sr_hz)))
        return samples, sgn.get_time_frame_s(len(samples), sr_hz)

    def iter_sampled_steps(self, sr_hz: float) -> Iterator[np.ndarray]:
        """Yield the steps of one output buffer that starts and ends at 0 V."""
        for index, stimulus in enumerate(self.stims):
            samples = self.clip_samples(stimulus.sample(sr_hz))

            # Replace only the outer samples so timing and step boundaries stay intact.
            if samples.size:
                if index == 0:
                    samples[0] = 0.0
                if index == len(self.stims) - 1:
                    samples[-1] = 0.0

            yield samples
