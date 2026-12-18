"""Generate synthetic experiments in the current NI-DAQ save format.

Run from the project root: uv run python -m tools.worm_recording_gen
Stimuli follow each other down rows; the 16 physical pins have separate columns.
"""

import argparse
import math
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd

from app.feature.acquisition.protocol_config import SAMPLE_RATE_DIVIDERS, ProtocolConfig
from app.feature.analysis.analysis_settings import AnalysisSettings
from app.feature.analysis.recording_layout import RecordingLayout
from app.feature.stimulus.pulse import Pulse
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.feature.stimulus.stimulus_generator import StimulusGenerator
from app.shared import data_io
from app.shared.constants import DEFAULT_LIMIT_V, DEFAULT_PIN_SPACING_MM
from app.shared.recording_metadata import build_recording_metadata
from app.shared.recording_schema import FileDetails, RecordingDocument

# Keep the timing of the synthetic example recordings stable.
EXAMPLE_SAMPLE_RATE_HZ = 15_600


def gen_dummy_recording(
    duration_s: float = 0.5,
    stimulus_count: int = 10,
    sample_rate_divider: int = 1,
) -> tuple[pd.DataFrame, dict]:
    """Return continuous pin data and a JSON payload ready for the save helpers.

    Each pin has a distinct sine frequency; amplitude increases with each
    stimulus. These deterministic signals test layout, not worm physiology.
    Stimulus duration is quantized exactly as in the stimulus generator.
    """
    if not math.isfinite(duration_s) or duration_s <= 0:
        raise ValueError("duration_s must be finite and positive")
    if type(stimulus_count) is not int or stimulus_count <= 0:
        raise ValueError("stimulus_count must be a positive integer")
    if sample_rate_divider not in SAMPLE_RATE_DIVIDERS:
        raise ValueError("sample_rate_divider must be a supported power of two")

    protocol = ProtocolConfig(0, 1, list(range(3, 17)), sample_rate_divider)
    rate = EXAMPLE_SAMPLE_RATE_HZ / sample_rate_divider
    stim_config = StimulusConfig(
        dur_s=duration_s,
        limit_v=DEFAULT_LIMIT_V,
        n_steps=stimulus_count,
        pulses=[
            Pulse(
                amp_v=0.1,
                start_s=duration_s / 10,
                dur_s=duration_s / 10,
                step_amp_v=0.1,
                is_monophasic=True,
            )
        ],
    )
    stimulus_size = stim_config.stim.n_samples(rate)
    if stimulus_size == 0:
        raise ValueError("duration_s must produce at least one sample per stimulus")
    generator = StimulusGenerator(stim_config)
    _, timestamps = generator.sample_all(rate)
    metadata = build_recording_metadata(
        "SyntheticDAQ", rate, stimulus_size, stimulus_count, len(timestamps)
    )

    sample_indices = np.arange(len(timestamps))
    local_times = (sample_indices % stimulus_size) / rate
    step_amplitudes = (sample_indices // stimulus_size + 1) / stimulus_count
    data = {"t_(s)": timestamps}
    for index, column in enumerate(metadata["column_to_pin"]):
        # Frequencies stay below Nyquist at every supported divider.
        frequency = rate * (index + 1) / 128
        data[column] = (
            0.05
            * (index + 1)
            * step_amplitudes
            * np.sin(2 * np.pi * frequency * local_times)
        )

    config = stim_config.to_dict()
    payload = {
        "metadata": metadata,
        "experiment_config": {
            "stim_config": config,
            "protocol_config": asdict(protocol),
        },
    }
    return pd.DataFrame(data), payload


def write_simulation(
    path: Path, data: pd.DataFrame, payload: dict, generator: str
) -> Path:
    """Save each example through the same experiment writer as the application."""
    if path.suffix.lower() != ".worm":
        raise ValueError("The output filename must end in .worm.")

    metadata = payload["metadata"].copy()
    simulation = {"generator": generator, **metadata.get("simulation", {})}
    for key in ("propagation", "stimulation_artifact", "io_stimulus"):
        if key in metadata:
            simulation[key] = metadata.pop(key)
    metadata["simulation"] = simulation
    metadata["pin_spacing_mm"] = DEFAULT_PIN_SPACING_MM
    layout = RecordingLayout.from_recording(data, metadata, payload["experiment_config"])
    # Match the dropdowns on first load, including recordings that skip early pins.
    analysis = AnalysisSettings(
        focused_pin=layout.pin_numbers[layout.channels[0]] if layout.channels else None,
        focused_stimulus=1 if layout.count else None,
    )
    document = RecordingDocument.capture(
        FileDetails.current(path), metadata, layout, analysis, len(data), layout.rate,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    if error := data_io.write_experiment(path, data, document):
        raise OSError(error)
    return path


def write_dummy_recording(
    output_path: Path | str = "data/test_recording.worm",
    duration_s: float = 0.5,
    stimulus_count: int = 10,
    sample_rate_divider: int = 1,
) -> Path:
    """Write a synthetic .worm experiment."""
    data, payload = gen_dummy_recording(duration_s, stimulus_count, sample_rate_divider)
    return write_simulation(Path(output_path), data, payload, "worm_recording_gen")


def main() -> None:
    """Generate a configurable recording for loading through the app UI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/test_recording.worm"))
    parser.add_argument(
        "--duration", type=float, default=0.5, help="Seconds per stimulus"
    )
    parser.add_argument("--stimuli", type=int, default=10)
    parser.add_argument("--divider", type=int, choices=SAMPLE_RATE_DIVIDERS, default=1)
    args = parser.parse_args()
    try:
        path = write_dummy_recording(
            args.output, args.duration, args.stimuli, args.divider
        )
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
