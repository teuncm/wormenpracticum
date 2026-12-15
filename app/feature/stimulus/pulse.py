from dataclasses import dataclass, replace

import numpy as np

import app.feature.stimulus.signal as sgn


@dataclass(frozen=True)
class Pulse(sgn.Signal):
    amp_v: float
    start_s: float
    dur_s: float
    step_amp_v: float = 0.0
    step_start_s: float = 0.0
    step_dur_s: float = 0.0
    is_monophasic: bool = False

    def next_step(self) -> "Pulse":
        """Advance the waveform without modifying an already published pulse."""
        return replace(
            self,
            amp_v=self.amp_v + self.step_amp_v,
            start_s=self.start_s + self.step_start_s,
            dur_s=self.dur_s + self.step_dur_s,
        )

    def v_bounds(self) -> tuple[float, float]:
        """Voltage bounds of the pulse."""
        if self.is_monophasic:
            return self.amp_v, self.amp_v
        else:
            return -abs(self.amp_v), abs(self.amp_v)

    def t_bounds(self, sr_hz: float) -> tuple[float, float]:
        """Time bounds of the quantized pulse."""
        sample_offset = sgn.quantize_time_point(time_s=self.start_s, sr_hz=sr_hz)
        n_samples = self.n_samples(sr_hz=sr_hz)

        t_min, t_max = sgn.get_time_bounds_s(
            n_samples=n_samples, sr_hz=sr_hz, sample_offset=sample_offset
        )

        return t_min, t_max

    def n_samples(self, sr_hz: float) -> int:
        """Number of samples in the pulse."""
        if self.dur_s <= 0:
            return 0

        n_samples = sgn.quantize_time_point(time_s=self.dur_s, sr_hz=sr_hz)

        # Guarantee that biphasic pulses have an even number of samples.
        # Causes truncation by at most one extra sample.
        if not self.is_monophasic and n_samples % 2 == 1:
            n_samples -= 1

        return max(n_samples, 0)

    def sample(self, sr_hz: float) -> np.ndarray:
        """Sample the pulse."""
        n_samples = self.n_samples(sr_hz)
        samples = np.zeros(n_samples)

        if n_samples == 0:
            return samples

        if self.is_monophasic:
            samples[:] = self.amp_v
        else:
            # Both phases have the same number of samples.
            split = n_samples // 2
            samples[:split] = self.amp_v
            samples[split:] = -self.amp_v

        return samples
