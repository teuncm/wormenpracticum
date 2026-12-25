from dataclasses import dataclass
from enum import IntEnum
from math import isfinite

DEFAULT_LOW_PASS_CUTOFF_HZ = 5000.0
DEFAULT_HIGH_PASS_CUTOFF_HZ = 1.0
DEFAULT_GAUSSIAN_SIGMA_MS = 0.025


class SmoothingMethod(IntEnum):
    """Index of the smoothing method in the selector and parameter stack."""

    BUTTERWORTH = 0
    GAUSSIAN = 1


@dataclass(frozen=True)
class FilterConfig:
    """Configuration for the filter stage."""

    low_pass_cutoff_hz: float
    suppress_50hz: bool
    remove_dc_offset: bool = True
    gaussian_sigma_ms: float = 0.0
    high_pass_cutoff_hz: float = 0.0
    invert_polarity: bool = False
    subtract_smoothed: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.subtract_smoothed, bool):
            raise TypeError("Subtract from original must be a boolean.")
        if self.subtract_smoothed and not self.gaussian_sigma_ms:
            raise ValueError("Subtract from original requires Gaussian smoothing.")

        for value in (
            self.low_pass_cutoff_hz,
            self.high_pass_cutoff_hz,
            self.gaussian_sigma_ms,
        ):
            if not isfinite(value) or value < 0:
                raise ValueError("Filter parameters must be finite and nonnegative.")

        # Older protocols could store both. Prefer the explicitly enabled Gaussian filter.
        if self.gaussian_sigma_ms:
            object.__setattr__(self, "low_pass_cutoff_hz", 0.0)

    @property
    def requires_sample_rate(self) -> bool:
        """Only frequency and time based operations depend on the recording clock."""
        return (
            self.smoothing_method is not None
            or self.high_pass_cutoff_hz > 0
            or self.suppress_50hz
        )

    @property
    def smoothing_method(self) -> SmoothingMethod | None:
        """Determine the active method from the saved filter parameters."""
        if self.gaussian_sigma_ms:
            return SmoothingMethod.GAUSSIAN

        if self.low_pass_cutoff_hz:
            return SmoothingMethod.BUTTERWORTH

        return None
