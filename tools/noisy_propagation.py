"""Generate a noisy 16-pin recording with a synchronous stimulation artifact.

Run from the project root with uv run python -m tools.noisy_propagation.
Add --high-noise for a second recording with a shared response onset on pins 1 and 2.
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from app.feature.stimulus.signal import quantize_time_point
from app.shared.data_io import write_recording
from tools.propagation_data_gen import gen_propagation_recording

DEFAULT_OUTPUT = Path("data/noisy_propagation.csv")
HIGH_NOISE_OUTPUT = Path("data/noisy_propagation_2.csv")
DEFAULT_SEED = 42


def gen_noisy_propagation(
    *, seed: int = DEFAULT_SEED, stimulus_count: int = 10, high_noise: bool = False
) -> tuple[pd.DataFrame, dict]:
    """Superimpose pickup, mains hum and independent pin noise on delayed waves."""
    pulse_start_s = 0.001
    data, payload = gen_propagation_recording(
        stimulus_count=stimulus_count,
        wire_delay_s=0.00033,
        start_s=pulse_start_s if high_noise else 0.003,
    )
    metadata = payload["metadata"]
    rate = metadata["sample_rate_hz"]
    size = metadata["stimulus_size_samples"]
    rng = np.random.default_rng(seed)

    # Leave a short baseline before each pulse. Electrical pickup is synchronous
    # across pins, whereas the generated peak and trough travel along the array.
    pulse = payload["experiment_config"]["stim_config"]["pulses"][0]
    pulse["start_s"] = pulse_start_s
    onset = quantize_time_point(pulse["start_s"], rate)
    local_ms = (np.arange(size) - onset) * 1000 / rate
    spike = np.exp(-0.5 * ((local_ms - 0.13) / 0.065) ** 2)
    recovery = np.exp(-0.5 * ((local_ms - 0.39) / 0.12) ** 2)
    artifact = np.where(local_ms >= 0, spike - 0.35 * recovery, 0.0)
    artifact = np.tile(artifact / artifact.max(), stimulus_count)

    # The two stimulation pins have opposite polarity. Subsequent pins pick
    # up progressively less of the artifact, independent of response amplitude.
    pins = np.arange(1, 17)
    gains = 0.15 * 0.8 ** np.maximum(pins - 2, 0)
    gains[1] *= -1
    offsets = rng.choice([-1, 1], size=16) * rng.uniform(0.001, 0.004, size=16)

    if high_noise:
        # Both electrodes share the first wave. Copy the clean responses one
        # pin forward before adding independent offsets, pickup and noise.
        columns = list(metadata["pin_channels"])
        data[columns[1:]] = data[columns[:-1]].to_numpy(copy=True)
        delay = metadata["propagation"]["wire_delay_samples"]
        starts = onset + np.maximum(pins - 2, 0) * delay
        metadata["propagation"]["start_sample_by_pin"] = starts.tolist()

    noise_std_v = 0.0016 if high_noise else 0.0007
    hum_peak_v = 0.0006
    times = data["t_(s)"].to_numpy()
    hum = hum_peak_v * np.sin(2 * np.pi * 50 * times + rng.uniform(0, 2 * np.pi))
    for column, pin in metadata["pin_channels"].items():
        noise = rng.normal(0, noise_std_v, len(data))
        data[column] += offsets[pin - 1] + gains[pin - 1] * artifact + hum + noise

    # Preserve the physical protocol. The first two channels are synthetic
    # observations of the stimulation pins, unavailable in a normal recording.
    metadata["device_name"] = "Synthetic noisy propagation"
    metadata["simulation"] = {
        "seed": seed,
        "synthetic_stimulation_traces": [1, 2],
        "artifact_onset_sample": onset,
        "artifact_peak_v_by_pin": gains.tolist(),
        "baseline_v_by_pin": offsets.tolist(),
        "noise_std_v": noise_std_v,
        "hum_hz": 50,
        "hum_peak_v": hum_peak_v,
    }
    return data, payload


def write_noisy_propagation(
    output: Path | None = None,
    *,
    seed: int = DEFAULT_SEED,
    stimulus_count: int = 10,
    high_noise: bool = False,
) -> tuple[Path, Path]:
    """Save a matched CSV and JSON pair using the app's recording writer."""
    if output is None:
        output = HIGH_NOISE_OUTPUT if high_noise else DEFAULT_OUTPUT
    if output.suffix.lower() != ".csv":
        raise ValueError("Output must be a CSV file.")
    data, payload = gen_noisy_propagation(
        seed=seed, stimulus_count=stimulus_count, high_noise=high_noise
    )
    sidecar = output.with_suffix(".json")
    payload["metadata"].update(file=output.name, metadata_file=sidecar.name)
    output.parent.mkdir(parents=True, exist_ok=True)
    if error := write_recording(output, data, payload):
        raise OSError(error)
    return output, sidecar


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--high-noise", action="store_true")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--stimuli", type=int, default=10)
    args = parser.parse_args()
    for path in write_noisy_propagation(
        args.output, seed=args.seed, stimulus_count=args.stimuli, high_noise=args.high_noise
    ):
        print(path)
