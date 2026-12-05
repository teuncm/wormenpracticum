from math import isfinite

import numpy as np
import pandas as pd
from scipy.ndimage import gaussian_filter as smooth_gaussian
from scipy.signal import butter, iirnotch, sosfiltfilt, tf2sos

from app.feature.filter.filter_config import FilterConfig, SmoothingMethod
from app.shared.recording_metadata import recording_sample_rate


def filter_recording(
    raw: pd.DataFrame, config: FilterConfig, sample_rate_hz: float | None
) -> pd.DataFrame:
    """Filter voltage channels while preserving timestamps and missing samples."""
    channels = [column for column in raw if column != "t_(s)"]
    if not channels:
        raise ValueError("The recording has no voltage channels.")

    sigma_ms = config.gaussian_sigma_ms
    if not isfinite(sigma_ms) or sigma_ms < 0:
        raise ValueError("Gaussian standard deviation must be finite and nonnegative.")

    method = config.smoothing_method
    smoothing = None
    stages = []
    if method is not None or config.suppress_50hz:
        sample_rate_hz = recording_sample_rate(raw, sample_rate_hz)
        nyquist = sample_rate_hz / 2

        if sigma_ms:
            smoothing = gaussian_filter(sample_rate_hz, sigma_ms / 1000)

        if (
            method == SmoothingMethod.BUTTERWORTH
            and config.low_pass_cutoff_hz >= nyquist
        ):
            raise ValueError(
                f"Set the low-pass cutoff below {nyquist:g} Hz or turn it off."
            )

        if config.suppress_50hz:
            if 50 >= nyquist:
                raise ValueError("Turn off 50 Hz suppression for this sample rate.")
            stages.append(tf2sos(*iirnotch(50, Q=30, fs=sample_rate_hz)))

        if method == SmoothingMethod.BUTTERWORTH:
            stages.append(_lowpass_sos(sample_rate_hz, config.low_pass_cutoff_hz))

    # Pandas copy-on-write keeps the result independent without copying the
    # raw samples and timestamps before replacing the filtered columns.
    filtered = raw.copy(deep=False)
    if not stages and smoothing is None and not config.remove_dc_offset:
        return filtered

    # Apply the notch and Butterworth sections together in one forward–backward pass.
    coefficients = np.vstack(stages) if stages else None
    has_smoothing = coefficients is not None or smoothing is not None

    def filter_segment(samples: np.ndarray) -> np.ndarray:
        if coefficients is not None:
            samples = _apply_zero_phase(coefficients, samples)
        if smoothing is not None:
            samples = smoothing(samples)
        return samples

    for column in channels:
        samples = raw[column].to_numpy(dtype=float)
        finite = np.isfinite(samples)

        if samples.size and finite.all():
            # Complete channels can go directly into SciPy without a gap scan or input copy.
            samples = filter_segment(samples)
            if config.remove_dc_offset:
                # Short stimulation artifacts can skew a channel's mean.
                baseline = np.median(samples)
                if has_smoothing:
                    # SciPy's output is independent of the raw column.
                    samples -= baseline
                else:
                    samples = samples - baseline
        else:
            # Filter each uninterrupted run so missing samples don't contaminate a channel.
            samples = samples.copy()
            if has_smoothing:
                edges = np.flatnonzero(np.diff(finite, prepend=False, append=False))
                for start, end in edges.reshape(-1, 2):
                    samples[start:end] = filter_segment(samples[start:end])

            if config.remove_dc_offset and finite.any():
                valid_samples = samples[finite]
                valid_samples -= np.median(valid_samples)
                samples[finite] = valid_samples

        # Assign an aligned Series so pandas can adopt the result with copy-on-write.
        filtered[column] = pd.Series(samples, index=raw.index, copy=False)

    return filtered


def gaussian_filter(sample_rate: float, sigma_seconds: float):
    """Build a centered Gaussian smoother with a standard deviation in seconds."""
    sigma = sigma_seconds * sample_rate

    def filter(data: np.ndarray) -> np.ndarray:
        return smooth_gaussian(data, sigma=sigma)

    return filter


def _lowpass_sos(sample_rate: float, cutoff_hz: float, order: int = 4):
    return butter(order, cutoff_hz, btype="low", fs=sample_rate, output="sos")


def _apply_zero_phase(sos, data: np.ndarray) -> np.ndarray:
    # A gap can leave a run shorter than SciPy's default padding.
    return sosfiltfilt(sos, data, axis=-1, padtype=None)  # pyright: ignore[reportArgumentType]


def lowpass_filter(sample_rate: float, cutoff_hz: float, order: int = 4):
    """Build a forward–backward Butterworth low-pass filter."""
    sos = _lowpass_sos(sample_rate, cutoff_hz, order)

    def filter(data: np.ndarray) -> np.ndarray:
        return _apply_zero_phase(sos, data)

    return filter
