from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pytest

from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.nidaq import nidaq_controller as module
from app.feature.stimulus.pulse import Pulse
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.feature.stimulus.stimulus_generator import StimulusGenerator


@pytest.mark.parametrize("duration", [0.5, 0.0])
@pytest.mark.parametrize("divider", [1, 4])
@pytest.mark.parametrize("pins", [[], [2], [2, 11, 16]])
def test_execute_concatenated_buffer(monkeypatch, duration, divider, pins):
    generator = StimulusGenerator(
        StimulusConfig(
            dur_s=duration,
            limit_v=3.0,
            n_steps=10,
            pulses=[
                Pulse(
                    amp_v=0.1,
                    start_s=0.0,
                    dur_s=0.25,
                    step_amp_v=0.1,
                    is_monophasic=True,
                )
            ],
        )
    )
    model = SimpleNamespace(
        stim_generator=generator,
        analysis=SimpleNamespace(pin_spacing_mm=4.5),
        protocol_config=ProtocolConfig(
            positive_channel=4,
            negative_channel=8,
            selected_pins=pins,
            sample_rate_divider=divider,
        ),
        update_recording=MagicMock(),
    )
    tasks = [MagicMock() for _ in range(3)]
    for task in tasks:
        task.__enter__.return_value = task
    task_factory = MagicMock(side_effect=tasks)
    monkeypatch.setattr(module, "Task", task_factory)
    writer = MagicMock()
    reader = MagicMock()
    writer_factory = MagicMock(return_value=writer)
    monkeypatch.setattr(module, "AnalogMultiChannelWriter", writer_factory)
    monkeypatch.setattr(module, "AnalogMultiChannelReader", lambda stream: reader)
    events = []
    writer.write_many_sample.side_effect = lambda *a, **kw: events.append("preload")
    tasks[1].start.side_effect = lambda: events.append("start_ai")
    tasks[2].start.side_effect = lambda: events.append("start_ao")

    def read_samples(data, **kwargs):
        assert data.shape[0] == len(pins)
        for row, pin in enumerate(pins):
            data[row] = pin * 100000 + np.arange(data.shape[1])
        events.append("read")

    reader.read_many_sample.side_effect = read_samples
    controller = module.NidaqController(SimpleNamespace(device_name="Dev1"), model)

    if not pins or duration == 0:
        error = "at least one recording pin" if not pins else "must contain samples"
        with pytest.raises(ValueError, match=error):
            controller.execute()
        task_factory.assert_not_called()
        model.update_recording.assert_not_called()
        return

    controller.execute()

    digital, ai, ao = tasks
    assert events == ["preload", "start_ai", "start_ao", "read"]
    writer_factory.assert_called_once_with(ao.out_stream)
    assert writer.auto_start is False
    digital.write.assert_called_once_with([132, 144])
    ai.ai_channels.add_ai_voltage_chan.assert_called_once_with(
        ",".join(f"Dev1/ai{pin - 1}" for pin in pins),
        terminal_config=module.TerminalConfiguration.RSE,
    )
    writer.write_many_sample.assert_called_once()
    output = writer.write_many_sample.call_args.args[0]
    rate = 250_000 / (len(pins) * divider)
    step_samples = int(0.5 * rate)
    pulse_samples = int(0.25 * rate)
    n_samples = step_samples * 10
    assert output.shape == (2, n_samples)
    timeout = n_samples / rate + 2.0
    assert writer.write_many_sample.call_args.kwargs == {"timeout": timeout}
    for step in range(10):
        np.testing.assert_allclose(
            output[0, step * step_samples : step * step_samples + pulse_samples],
            0.1 * (step + 1),
        )
        np.testing.assert_array_equal(
            output[0, step * step_samples + pulse_samples : (step + 1) * step_samples],
            0,
        )
    np.testing.assert_array_equal(output[1], -output[0])
    for task in (ai, ao):
        timing = task.timing.cfg_samp_clk_timing.call_args.kwargs
        assert timing["samps_per_chan"] == n_samples
        assert timing["rate"] == rate
        assert timing["sample_mode"] == module.AcquisitionType.FINITE
    assert (
        ai.timing.cfg_samp_clk_timing.call_args.kwargs["source"]
        == "/Dev1/ao/SampleClock"
    )
    ai.triggers.start_trigger.cfg_dig_edge_start_trig.assert_called_once_with(
        "/Dev1/ao/StartTrigger"
    )
    assert reader.read_many_sample.call_args.kwargs == {
        "number_of_samples_per_channel": n_samples,
        "timeout": timeout,
    }
    ao.wait_until_done.assert_called_once_with(timeout=timeout)
    model.update_recording.assert_called_once()
    data, metadata, config = model.update_recording.call_args.args
    channels = {f"ai{pin - 1}_(V)": pin for pin in pins}
    assert data.shape == (n_samples, len(pins) + 1)
    assert list(data.columns) == ["t_(s)", *channels]
    np.testing.assert_array_equal(data["t_(s)"], np.arange(n_samples) / rate)
    for channel, pin in channels.items():
        np.testing.assert_array_equal(
            data[channel], pin * 100000 + np.arange(n_samples)
        )
    assert datetime.fromisoformat(metadata.pop("recorded_at")).utcoffset() is not None
    assert metadata == {
        "device_name": "Dev1",
        "pin_spacing_mm": 4.5,
        "stimulus_peak_voltages_v": np.abs(output[0].reshape(10, -1)).max(axis=1).tolist(),
        "sample_rate_hz": rate,
        "samples_per_stimulus": step_samples,
        "stimulus_count": 10,
        "total_samples": n_samples,
        "duration_s": n_samples / rate,
        "column_to_pin": channels,
    }
    assert config["stim_config"] == generator.config.to_dict()
    assert config["protocol_config"]["sample_rate_divider"] == divider


@pytest.mark.parametrize(
    ("positive", "negative"), [([], 1), ([0, 2], 1), (0, []), (0, [1, 2]), (0, 0)]
)
def test_execute_rejects_invalid_stimulation_pair_before_opening_tasks(
    monkeypatch, positive, negative
):
    tasks = MagicMock()
    monkeypatch.setattr(module, "Task", tasks)
    model = SimpleNamespace(protocol_config=ProtocolConfig(positive, negative, [4]))
    controller = module.NidaqController(SimpleNamespace(device_name="Dev1"), model)

    with pytest.raises(ValueError, match="exactly one"):
        controller.execute()

    tasks.assert_not_called()


@pytest.mark.parametrize("available", [False, True])
def test_run_requires_device_discovery(available):
    controller = module.NidaqController(
        SimpleNamespace(device_status="No device available"), SimpleNamespace()
    )
    controller.discover = MagicMock(return_value=available)
    controller.execute = MagicMock()

    if available:
        controller.run()
        controller.execute.assert_called_once_with()
    else:
        with pytest.raises(RuntimeError, match="No device available"):
            controller.run()
        controller.execute.assert_not_called()
