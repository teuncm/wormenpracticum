"""Generate an input–output sweep with a step from artifact-only to neural response.

Run from the project root: uv run python -m tools.io_stimulus
"""

import argparse
import math
from pathlib import Path

import numpy as np
import pandas as pd

from app.feature.acquisition.protocol_config import SAMPLE_RATE_DIVIDERS
from app.feature.stimulus.signal import quantize_time_point
from app.shared import data_io
from app.shared.constants import DEFAULT_LIMIT_V
from tools.propagation_data_gen import gen_propagation_recording


def gen_io_recording(
    *,
    stimulus_count: int = 10,
    start_voltage_v: float = 0.1,
    end_voltage_v: float = 1.0,
    response_delay_s: float = 0.001,
    artifact_amplitude_v: float = 0.05,
    artifact_width_s: float = 0.0002,
    **propagation_options,
) -> tuple[pd.DataFrame, dict]:
    """Keep every artifact and add the propagated response after the midpoint."""
    if type(stimulus_count) is not int or stimulus_count < 2:
        raise ValueError("stimulus_count must be an integer of at least two")
    if not (
        math.isfinite(start_voltage_v)
        and math.isfinite(end_voltage_v)
        and 0 < start_voltage_v < end_voltage_v <= DEFAULT_LIMIT_V
    ):
        raise ValueError(
            f"Stimulation voltages must increase within (0, {DEFAULT_LIMIT_V:g}] V"
        )

    for name, value in (
        ("response_delay_s", response_delay_s),
        ("artifact_amplitude_v", artifact_amplitude_v),
        ("artifact_width_s", artifact_width_s),
    ):
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be finite and positive")

    data, payload = gen_propagation_recording(
        stimulus_count=stimulus_count, **propagation_options
    )
    metadata = payload["metadata"]
    rate = metadata["sample_rate_hz"]
    propagation = metadata["propagation"]
    delay = quantize_time_point(response_delay_s, rate)

    # Equal, opposite Gaussian lobes put a clear stimulation transient on every trial.
    radius = max(1, math.ceil(artifact_width_s * rate / 2))
    offsets = np.arange(-radius, radius + 1)
    lobe = artifact_amplitude_v * np.exp(-0.5 * (offsets / (radius / 3)) ** 2)
    artifact = np.concatenate((lobe, -lobe))
    artifact_end = propagation["start_sample"] - delay
    artifact_start = artifact_end - artifact.size
    if delay < 1 or artifact_start < 0:
        raise ValueError(
            "The artifact and response delay must fit before the first wave onset"
        )

    pulse = payload["stim_config"]["pulses"][0]
    step_voltage_v = (end_voltage_v - start_voltage_v) / (stimulus_count - 1)
    # Round up one float step so floor-based sampling recovers the intended indices.
    pulse.update(
        amp_v=start_voltage_v,
        step_amp_v=step_voltage_v,
        start_s=math.nextafter(artifact_start / rate, math.inf),
        dur_s=math.nextafter(artifact.size / rate, math.inf),
        is_monophasic=False,
    )

    # The stimulus is simultaneous across pins. Only the neural wave propagates.
    silent_count = stimulus_count // 2
    size = metadata["stimulus_size_samples"]
    for column in metadata["pin_channels"]:
        trials = data[column].to_numpy(copy=True).reshape(stimulus_count, size)
        trials[:silent_count] = 0.0
        trials[:, artifact_start:artifact_end] += artifact
        data[column] = trials.ravel()

    metadata["device_name"] = "SyntheticIOStimulusDAQ"
    metadata["stimulation_artifact"] = {
        "shape": "biphasic_gaussian",
        "amplitude_v": artifact_amplitude_v,
        "start_sample": artifact_start,
        "end_sample_exclusive": artifact_end,
    }
    metadata["io_stimulus"] = {
        "first_response_stimulus": silent_count + 1,
        "threshold_voltage_v": start_voltage_v + silent_count * step_voltage_v,
        "response_delay_samples": delay,
        "response_delay_s": delay / rate,
    }
    return data, payload


def write_io_recording(
    output_path: Path | str = "data/io_stimulus.csv", **options
) -> tuple[Path, Path]:
    """Save the sweep and its JSON sidecar for File → Load data."""
    csv_path = Path(output_path)
    if csv_path.suffix.lower() != ".csv":
        raise ValueError("output_path must end in .csv")

    data, payload = gen_io_recording(**options)
    json_path = csv_path.with_suffix(".json")
    payload["metadata"]["file"] = csv_path.name
    payload["metadata"]["metadata_file"] = json_path.name
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    if error := data_io.write_recording(csv_path, data, payload):
        raise OSError(error)
    return csv_path, json_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/io_stimulus.csv"))
    parser.add_argument(
        "--duration", type=float, default=0.02, help="Seconds per stimulus"
    )
    parser.add_argument("--stimuli", type=int, default=10)
    parser.add_argument("--divider", type=int, choices=SAMPLE_RATE_DIVIDERS, default=1)
    parser.add_argument("--start-v", type=float, default=0.1)
    parser.add_argument("--end-v", type=float, default=1.0)
    parser.add_argument(
        "--response-delay-ms",
        type=float,
        default=1.0,
        help="Delay from the end of stimulation to the response on pin 1 in ms",
    )
    args = parser.parse_args()

    try:
        csv_path, json_path = write_io_recording(
            args.output,
            duration_s=args.duration,
            stimulus_count=args.stimuli,
            sample_rate_divider=args.divider,
            start_voltage_v=args.start_v,
            end_voltage_v=args.end_v,
            response_delay_s=args.response_delay_ms / 1000,
        )
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"Wrote {csv_path} and {json_path}")


if __name__ == "__main__":
    main()
