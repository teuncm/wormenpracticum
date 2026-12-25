import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
from scipy.ndimage import gaussian_filter1d
from scipy.signal import butter, iirnotch, sosfiltfilt, tf2sos

from app.feature.filter.filter_config import FilterConfig, SmoothingMethod
from app.shared.recording_metadata import recording_sample_rate

# Serialize recording jobs separately from their parallel channel operations.
filter_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="recording-filter")

# SciPy's IIR filters and NumPy's median release the GIL, so channels of a long
# recording can be processed in parallel. Each channel is filtered on its own,
# so splitting the channels does not change any result.
_CHANNEL_WORKERS = min(8, os.cpu_count() or 1)
_channel_pool = ThreadPoolExecutor(
    max_workers=_CHANNEL_WORKERS, thread_name_prefix="filter-channels"
)
_PARALLEL_MIN_SAMPLES = 1_000_000


def _map_channels(
    function: Callable[[np.ndarray], np.ndarray], block: np.ndarray
) -> np.ndarray:
    """Apply a per-channel operation to rows of a block, in parallel when large."""
    workers = min(_CHANNEL_WORKERS, block.shape[0])
    if workers < 2 or block.size < _PARALLEL_MIN_SAMPLES:
        return function(block)
    chunks = np.array_split(block, workers)
    return np.concatenate(list(_channel_pool.map(function, chunks)))


def _channel_medians(block: np.ndarray) -> np.ndarray:
    return np.median(block, axis=1, keepdims=True)


def filter_recording(
    raw: pd.DataFrame, config: FilterConfig, sample_rate_hz: float | None
) -> pd.DataFrame:
    """Filter voltage channels while preserving timestamps and missing samples."""
    channels = [column for column in raw if column != "t_(s)"]
    if not channels:
        raise ValueError("The recording has no voltage channels.")

    smoothing = None
    coefficients = None
    use_time_filters = config.requires_sample_rate
    if use_time_filters:
        sample_rate_hz = recording_sample_rate(raw, sample_rate_hz)
        coefficients = _filter_sections(config, sample_rate_hz)
        if config.gaussian_sigma_ms:
            smoothing = gaussian_filter(sample_rate_hz, config.gaussian_sigma_ms / 1000)

    # Pandas copy-on-write keeps the result independent without copying the
    # raw samples and timestamps before replacing the filtered columns.
    filtered = raw.copy(deep=False)
    if not (use_time_filters or config.remove_dc_offset or config.invert_polarity):
        return filtered

    def filter_segment(samples: np.ndarray) -> np.ndarray:
        if coefficients is not None:
            samples = _apply_zero_phase(coefficients, samples)
        if smoothing is not None:
            smoothed = smoothing(samples)
            if config.subtract_smoothed:
                # Reuse the Gaussian output buffer for the residual on each channel.
                np.subtract(samples, smoothed, out=smoothed)
            return smoothed
        return samples

    # One contiguous row per channel so SciPy can filter every channel in a single call.
    # The stacked copy belongs to this function, so it can be modified in place.
    values = np.stack([raw[column].to_numpy(dtype=float) for column in channels])
    finite = np.isfinite(values)
    if config.invert_polarity:
        # Invert all pins together, leaving timestamps and missing samples untouched.
        np.negative(values, out=values, where=finite)

    complete = finite.all(axis=1) if values.shape[1] else np.zeros(len(channels), bool)
    results: dict[str, np.ndarray] = {}

    if complete.any():
        block = values if complete.all() else values[complete]
        if coefficients is not None:
            block = _map_channels(filter_segment, block)
        elif use_time_filters:
            # SciPy's Gaussian filter holds the GIL, so threads would only add overhead.
            block = filter_segment(block)
        if config.remove_dc_offset:
            # Short stimulation artifacts can skew a channel's mean.
            block -= _map_channels(_channel_medians, block)
        complete_columns = (c for c, ok in zip(channels, complete, strict=True) if ok)
        results.update(zip(complete_columns, block, strict=True))

    for index in np.flatnonzero(~complete):
        # Filter each uninterrupted run so missing samples don't contaminate a channel.
        samples = values[index]
        valid = finite[index]
        if use_time_filters:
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

    if config.high_pass_cutoff_hz:
        if config.high_pass_cutoff_hz >= nyquist:
            raise ValueError(
                f"Set the high-pass cutoff below {nyquist:g} Hz or turn it off."
            )
        if 0 < config.low_pass_cutoff_hz <= config.high_pass_cutoff_hz:
            raise ValueError("Set the high-pass cutoff below the low-pass cutoff.")
        stages.append(_butterworth_sos(rate, config.high_pass_cutoff_hz, "high"))

    if config.smoothing_method == SmoothingMethod.BUTTERWORTH:
        if config.low_pass_cutoff_hz >= nyquist:
            raise ValueError(
                f"Set the low-pass cutoff below {nyquist:g} Hz or turn it off."
            )
        stages.append(_butterworth_sos(rate, config.low_pass_cutoff_hz, "low"))

    return np.vstack(stages) if stages else None


def gaussian_filter(sample_rate: float, sigma_seconds: float):
    """Build a centered Gaussian smoother with a standard deviation in seconds."""
    sigma = sigma_seconds * sample_rate

    def filter(data: np.ndarray) -> np.ndarray:
        return gaussian_filter1d(data, sigma=sigma, axis=-1)

    return filter


def _butterworth_sos(sample_rate: float, cutoff_hz: float, kind: str, order: int = 4):
    return butter(order, cutoff_hz, btype=kind, fs=sample_rate, output="sos")


def _apply_zero_phase(sos, data: np.ndarray) -> np.ndarray:
    # A gap can leave a run shorter than SciPy's default padding.
    return sosfiltfilt(sos, data, axis=-1, padtype=None)  # pyright: ignore[reportArgumentType]


def lowpass_filter(sample_rate: float, cutoff_hz: float, order: int = 4):
    """Build a forward–backward Butterworth low-pass filter."""
    sos = _butterworth_sos(sample_rate, cutoff_hz, "low", order)

    def filter(data: np.ndarray) -> np.ndarray:
        return _apply_zero_phase(sos, data)

    return filter
