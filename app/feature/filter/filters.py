from math import isfinite

import numpy as np
import pandas as pd
from scipy.ndimage import gaussian_filter1d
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

    smoothing = None
    coefficients = None
    if config.smoothing_method is not None or config.suppress_50hz:
        sample_rate_hz = recording_sample_rate(raw, sample_rate_hz)
        coefficients = _filter_sections(config, sample_rate_hz)
        if sigma_ms:
            smoothing = gaussian_filter(sample_rate_hz, sigma_ms / 1000)

    # Pandas copy-on-write keeps the result independent without copying the
    # raw samples and timestamps before replacing the filtered columns.
    filtered = raw.copy(deep=False)
    if coefficients is None and smoothing is None and not config.remove_dc_offset:
        return filtered

    has_smoothing = coefficients is not None or smoothing is not None

    def filter_segment(samples: np.ndarray) -> np.ndarray:
        if coefficients is not None:
            samples = _apply_zero_phase(coefficients, samples)
        if smoothing is not None:
            samples = smoothing(samples)
        return samples

    # One contiguous row per channel so SciPy can filter every channel in a single call.
    # The stacked copy belongs to this function, so it can be modified in place.
    values = np.stack([raw[column].to_numpy(dtype=float) for column in channels])
    finite = np.isfinite(values)
    complete = finite.all(axis=1) if values.shape[1] else np.zeros(len(channels), bool)
    results: dict[str, np.ndarray] = {}

    if complete.any():
        block = values if complete.all() else values[complete]
        if has_smoothing:
            block = filter_segment(block)
        if config.remove_dc_offset:
            # Short stimulation artifacts can skew a channel's mean.
            block -= np.median(block, axis=1, keepdims=True)
        complete_columns = (c for c, ok in zip(channels, complete, strict=True) if ok)
        results.update(zip(complete_columns, block, strict=True))

    for index in np.flatnonzero(~complete):
        # Filter each uninterrupted run so missing samples don't contaminate a channel.
        samples = values[index]
        valid = finite[index]
        if has_smoothing:
            edges = np.flatnonzero(np.diff(valid, prepend=False, append=False))
            for start, end in edges.reshape(-1, 2):
                samples[start:end] = filter_segment(samples[start:end])

        if config.remove_dc_offset and valid.any():
            valid_samples = samples[valid]
            valid_samples -= np.median(valid_samples)
            samples[valid] = valid_samples
        results[channels[index]] = samples

    for column in channels:
        # Assign an aligned Series so pandas can adopt the result with copy-on-write.
        filtered[column] = pd.Series(results[column], index=raw.index, copy=False)

    return filtered


def _filter_sections(config: FilterConfig, rate: float) -> np.ndarray | None:
    """Combine the notch and Butterworth stages for one forward-backward pass."""
    nyquist = rate / 2
    stages = []
    if config.suppress_50hz:
        if 50 >= nyquist:
            raise ValueError("Turn off 50 Hz suppression for this sample rate.")
        stages.append(tf2sos(*iirnotch(50, Q=30, fs=rate)))

    if config.smoothing_method == SmoothingMethod.BUTTERWORTH:
        if config.low_pass_cutoff_hz >= nyquist:
            raise ValueError(
                f"Set the low-pass cutoff below {nyquist:g} Hz or turn it off."
            )
        stages.append(_lowpass_sos(rate, config.low_pass_cutoff_hz))

    return np.vstack(stages) if stages else None


def gaussian_filter(sample_rate: float, sigma_seconds: float):
    """Build a centered Gaussian smoother with a standard deviation in seconds."""
    sigma = sigma_seconds * sample_rate

    def filter(data: np.ndarray) -> np.ndarray:
        return gaussian_filter1d(data, sigma=sigma, axis=-1)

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
