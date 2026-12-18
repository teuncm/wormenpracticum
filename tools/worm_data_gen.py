from pathlib import Path

import numpy as np
import pandas as pd

import app.feature.stimulus.signal as sgn
from tools.worm_recording_gen import write_simulation


def gen_dummy_data(
    t_max, sample_rate, num_i_chan, num_o_chan, num_stims, num_reps=1
) -> pd.DataFrame:
    """Generate synthetic input and output channels for each stimulus."""
    N = sgn.quantize_time_point(time_s=t_max, sr_hz=sample_rate)

    # Generate the signals from the same rounded timestamps that are written to CSV.
    timestamps = np.round(np.linspace(0, t_max, num=N, endpoint=False), 5)

    t = pd.Series(timestamps, name="t_(s)")

    dummy_idx = 0
    stim_list = []

    for i in range(num_stims):
        for j in range(num_i_chan):
            dummy_idx += 1
            signal = sin(timestamps, freq_hz=dummy_idx * 1000)
            stim_list.append(pd.Series(signal, name=f"s{i}_i{j}_(V)"))

        for j in range(num_o_chan):
            for k in range(num_reps):
                dummy_idx += 1
                signal = sin(timestamps, freq_hz=dummy_idx * 1000)
                stim_list.append(pd.Series(signal, name=f"s{i}_o{j}_r{k}_(V)"))

    df = pd.concat([t, *stim_list], axis=1)

    return df


def sin(t, freq_hz, amp_v=1.0):
    """Generate sine wave signal."""
    return amp_v * np.sin(2 * np.pi * freq_hz * t)


def main():
    dummy_df = gen_dummy_data(
        t_max=0.0010,
        sample_rate=100000,
        num_i_chan=3,
        num_o_chan=2,
        num_stims=3,
        num_reps=3,
    )

    # The original generator stores each stimulus in its own group of columns.
    # Stack the groups on one timeline while retaining each output repetition.
    blocks = [
        dummy_df.filter(regex=f"^s{i}_").rename(columns=lambda c: c[3:])
        for i in range(3)
    ]
    data = pd.concat(blocks, ignore_index=True)
    data.insert(0, "t_(s)", np.arange(len(data)) / 100_000)
    metadata = {
        "sample_rate_hz": 100_000,
        "samples_per_stimulus": len(dummy_df),
        "stimulus_count": len(blocks),
        "simulation": {"num_i_chan": 3, "num_o_chan": 2, "num_reps": 3},
    }
    write_simulation(
        Path("data/test_data.worm"), data,
        {"metadata": metadata, "experiment_config": {}}, "worm_data_gen",
    )


if __name__ == "__main__":
    main()
