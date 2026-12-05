from dataclasses import dataclass
from enum import IntEnum

DEFAULT_LOW_PASS_CUTOFF_HZ = 5000.0
DEFAULT_GAUSSIAN_SIGMA_MS = 0.025


class SmoothingMethod(IntEnum):
    """Index of the smoothing method in the selector and parameter stack."""

    BUTTERWORTH = 0
    GAUSSIAN = 1


@dataclass
class FilterConfig:
    """Configuration for the filter stage."""

    low_pass_cutoff_hz: float
    suppress_50hz: bool
    remove_dc_offset: bool = True
    gaussian_sigma_ms: float = 0.0

    def __post_init__(self) -> None:
        # Older protocols could store both. Prefer the explicitly enabled Gaussian filter.
        if self.gaussian_sigma_ms:
            self.low_pass_cutoff_hz = 0.0

    @property
    def smoothing_method(self) -> SmoothingMethod | None:
        """Determine the active method from the saved filter parameters."""
        if self.gaussian_sigma_ms:
            return SmoothingMethod.GAUSSIAN

        if self.low_pass_cutoff_hz:
            return SmoothingMethod.BUTTERWORTH

        return None
