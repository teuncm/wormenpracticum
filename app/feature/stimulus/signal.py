import math
from abc import ABC, abstractmethod

import numpy as np


class Signal(ABC):
    @abstractmethod
    def v_bounds(self) -> tuple[float, float]:
        """Voltage bounds of the signal."""

    @abstractmethod
    def t_bounds(self, sr_hz: float) -> tuple[float, float]:
        """Time bounds of the signal."""

    @abstractmethod
    def n_samples(self, sr_hz: float) -> int:
        """Number of samples in the signal."""

    @abstractmethod
    def sample(self, sr_hz: float) -> np.ndarray:
        """Sample the signal at the given sample rate."""


def quantize_time_point(time_s: float, sr_hz: float) -> int:
    """Quantize a time point to a sample offset."""
    # A grid-aligned time can multiply back to just below its sample index.
    # Preserve floor semantics for genuinely fractional sample positions.
    position = time_s * sr_hz
    nearest = round(position)
    if math.isclose(position, nearest, rel_tol=0, abs_tol=1e-9):
        return nearest
    return math.floor(position)


def get_time_frame_s(
    n_samples: int, sr_hz: float, sample_offset: int = 0
) -> np.ndarray:
    """Get sample timeframe using the given sample rate and sample offset."""
    timeframe = (np.arange(n_samples) + sample_offset) / sr_hz

    return timeframe


def get_time_point_s(sr_hz: float, sample_offset: int) -> float:
    """Get sample timepoint using the given sample rate and sample offset."""
    timepoint = sample_offset / sr_hz

    return timepoint


def get_time_bounds_s(
    n_samples: int, sr_hz: float, sample_offset: int = 0
) -> tuple[float, float]:
    """Get sample time bounds using the given sample rate and sample offset."""
    left = get_time_point_s(sr_hz=sr_hz, sample_offset=sample_offset)
    right = get_time_point_s(sr_hz=sr_hz, sample_offset=sample_offset + n_samples)

    return left, right
