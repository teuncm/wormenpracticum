import getpass
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import pandas as pd
from nidaqmx.constants import AcquisitionType, TaskMode, TerminalConfiguration
from nidaqmx.stream_readers import AnalogMultiChannelReader
from nidaqmx.stream_writers import AnalogMultiChannelWriter
from nidaqmx.task import Task

from app.feature.nidaq.capture_plan import CapturePlan
from app.feature.nidaq.nidaq_constants import (
    NI_DAQ_MAX_OUTPUT_V,
    NI_DAQ_STIMULATION_RATE_HZ,
    NI_DAQ_UNAVAILABLE_STATUS,
)
from app.feature.stimulus.signal import get_time_frame_s
from app.shared.constants import MAX_STIMULUS_VOLTAGE_V
from app.shared.formatting import format_sample_rate
from app.shared.recorded_setup import RecordedSetup
from app.shared.recording_metadata import build_recording_metadata


@dataclass(frozen=True, eq=False)
class Capture:
    """Everything the DAQ tasks need, prepared on the GUI thread from the model."""

    device_name: str
    plan: CapturePlan
    sample_rate_hz: float
    recorded_pins: tuple[int, ...]
    ao_data: np.ndarray
    routing: tuple[int, int]
    metadata: dict
    setup: RecordedSetup

    @property
    def duration_s(self) -> float:
        return self.plan.samples / self.sample_rate_hz


# Runs acquire(capture) and returns its result, for example off the GUI thread.
CaptureRunner = Callable[..., pd.DataFrame]


class NidaqController:
    def __init__(self, nidaq_model, app_model):
        self.nidaq_model = nidaq_model
        self.app_model = app_model

    def execute(self, runner: CaptureRunner | None = None):
        """Prepare from the model, acquire (optionally through runner) and commit."""
        capture = self.prepare()
        if runner is None:
            data = self.acquire(capture)
        else:
            data = runner(
                self.acquire, capture, label=f"Recording {capture.duration_s:.4g} s…"
            )
        self.app_model.update_recording(data, capture.metadata, capture.setup)

    def prepare(self) -> Capture:
        """Validate the design and build the output buffer without opening any tasks."""
        device_name = self.nidaq_model.device_name
        if device_name is None:
            raise RuntimeError(NI_DAQ_UNAVAILABLE_STATUS)

        protocol = self.app_model.protocol_config
        sr = protocol.sample_rate_hz
        pair = protocol.stimulation_pair
        if pair is None or sr is None:
            raise ValueError(protocol.recording_error)

        generator = self.app_model.stim_generator
        plan = CapturePlan.from_config(protocol, generator)
        if error := plan.error(self.nidaq_model.limits):
            raise ValueError(error)

        recorded_pins = protocol.selected_pins

        # Fill the two-channel buffer directly. A separate AO timestamp array
        # would be large and would never be used by the recorded dataframe.
        ao_data = np.empty((2, plan.output_samples), dtype=np.float64)
        steps = ao_data[0].reshape(plan.count, plan.output_step)
        waveforms = generator.iter_sampled_steps(NI_DAQ_STIMULATION_RATE_HZ)
        for step, waveform in zip(steps, waveforms, strict=True):
            step[:] = waveform

        # Keep the selected route connected even when the inverted waveform is disabled.
        if protocol.hold_negative_at_zero:
            ao_data[1].fill(0.0)
        else:
            np.negative(ao_data[0], out=ao_data[1])

        recording_setup = RecordedSetup(generator.config, protocol)
        recording_metadata = build_recording_metadata(
            device_name,
            sample_rate_hz=sr,
            samples_per_stimulus=plan.samples_per_stimulus,
            stimulation_rate_hz=NI_DAQ_STIMULATION_RATE_HZ,
            output_samples_per_stimulus=plan.output_step,
            stimulus_count=len(generator.stims),
            total_samples=plan.samples,
            recorded_pins=recorded_pins,
        )

        # A different user may later save this recording on another laptop.
        try:
            recording_metadata["recorded_by"] = getpass.getuser()
        except OSError:
            # An unavailable account name should not prevent acquisition.
            pass

        # Store the sampled command before any later change to generator behavior.
        recording_metadata["pin_spacing_mm"] = self.app_model.analysis.pin_spacing_mm
        peaks = np.maximum(steps.max(axis=1), -steps.min(axis=1))
        if not np.isfinite(peaks).all() or peaks.max() > MAX_STIMULUS_VOLTAGE_V:
            raise ValueError(f"Stimulus must stay within ±{MAX_STIMULUS_VOLTAGE_V:g} V.")
        recording_metadata["stimulus_peak_voltages_v"] = peaks.tolist()

        return Capture(
            device_name,
            plan,
            sr,
            recorded_pins,
            ao_data,
            self.generate_routing_mask(*pair),
            recording_metadata,
            recording_setup,
        )

    @staticmethod
    def acquire(capture: Capture) -> pd.DataFrame:
        """Start independent finite input and output clocks with one hardware trigger.

        Uses only the capture, so it can run on a worker thread. Adds recorded_at to
        the capture metadata.
        """
        plan, sr = capture.plan, capture.sample_rate_hz
        recorded_pins, ao_data = capture.recorded_pins, capture.ao_data
        recording_metadata = capture.metadata
        device_name = capture.device_name
        routing_word, routing_flags = capture.routing
        timeout = plan.samples / sr + 2.0

        with Task() as digital_output_task, Task() as ai_task, Task() as ao_task:
            digital_output_task.do_channels.add_do_chan(
                f"{device_name}/port0"
            )
            digital_output_task.do_channels.add_do_chan(
                f"{device_name}/port2"
            )

            # Scan only Record pins. The DAQ buffer and CSV use this same channel order.
            input_channels = ",".join(
                f"{device_name}/ai{pin - 1}" for pin in recorded_pins
            )
            ai_task.ai_channels.add_ai_voltage_chan(
                input_channels,
                terminal_config=TerminalConfiguration.RSE,
            )

            # Always drive both outputs, including a zero-volt reference.
            ao_task.ao_channels.add_ao_voltage_chan(
                f"{device_name}/ao0:1",
                min_val=-NI_DAQ_MAX_OUTPUT_V,
                max_val=NI_DAQ_MAX_OUTPUT_V,
            )

            ai_data = np.zeros((len(recorded_pins), plan.samples))

            # Each subsystem divides the onboard timebase independently.
            # Routing AO/SampleClock to AI would force the rates to be equal.
            ao_task.timing.cfg_samp_clk_timing(
                rate=NI_DAQ_STIMULATION_RATE_HZ,
                sample_mode=AcquisitionType.FINITE,
                samps_per_chan=plan.output_samples,
            )
            ai_task.timing.cfg_samp_clk_timing(
                rate=sr,
                sample_mode=AcquisitionType.FINITE,
                samps_per_chan=plan.samples,
            )

            ai_task.triggers.start_trigger.cfg_dig_edge_start_trig(
                f"/{device_name}/ao/StartTrigger"
            )

            # Reserve only on Record. Check routes, clock and buffer allocation
            # before changing the stimulation routing or starting either clock.
            ao_task.out_stream.output_buf_size = plan.output_samples
            for mode in (TaskMode.TASK_VERIFY, TaskMode.TASK_RESERVE):
                for task in (digital_output_task, ai_task, ao_task):
                    task.control(mode)

            # Reject clock coercion before writing the routing or stimulus data.
            for task, expected in (
                (ai_task, sr),
                (ao_task, NI_DAQ_STIMULATION_RATE_HZ),
            ):
                if not np.isclose(
                    task.timing.samp_clk_rate, expected, rtol=1e-10, atol=0
                ):
                    raise ValueError(
                        f"Device cannot generate the requested {format_sample_rate(expected)} clock."
                    )

            writer = AnalogMultiChannelWriter(ao_task.out_stream)
            writer.auto_start = False
            reader = AnalogMultiChannelReader(ai_task.in_stream)

            writer.write_many_sample(ao_data, timeout=timeout)
            digital_output_task.write([routing_word, routing_flags])

            # Arm the input before starting output so it catches the shared start trigger.
            ai_task.start()
            recording_metadata["recorded_at"] = datetime.now().astimezone().isoformat()
            ao_task.start()

            reader.read_many_sample(
                ai_data,
                number_of_samples_per_channel=plan.samples,
                timeout=timeout,
            )

            ao_task.wait_until_done(timeout=timeout)

        df = pd.DataFrame(ai_data.T, columns=list(recording_metadata["column_to_pin"]))
        df.insert(0, "t_(s)", get_time_frame_s(plan.samples, sr))
        return df

    def run(self, runner: CaptureRunner | None = None):
        """Use the most recent completed poll without blocking on another driver query."""
        if self.nidaq_model.device_name is None:
            raise RuntimeError(self.nidaq_model.device_status)
        self.execute(runner)

    def generate_routing_mask(
        self, positive_channel: int, negative_channel: int
    ) -> tuple[int, int]:
        """
        Convert selected stimulation channels into the two routing bytes
        expected by the UvA routing hardware.

        Returns:
            routing_word: selector byte for the two stim channels
            routing_flags: control/enable byte
        """
        if not (1 <= positive_channel <= 16):
            raise ValueError("positive_channel must be in 1..16")
        if not (1 <= negative_channel <= 16):
            raise ValueError("negative_channel must be in 1..16")
        if positive_channel == negative_channel:
            raise ValueError("positive_channel and negative_channel must differ")

        # MATLAB: nulcode = 16 + 32 + 64 + 128 = 240
        routing_flags = 0b11110000
        routing_word = 0

        # Positive stim goes in low nibble
        if positive_channel > 1:
            routing_word += positive_channel - 1
            routing_flags -= 32  # clear bit 5

        # Negative stim goes in high nibble
        if negative_channel > 1:
            routing_word += (negative_channel - 1) * 16
            routing_flags -= 64  # clear bit 6

        # Keep bit 7 on, matching the MATLAB logic
        if routing_flags < 128:
            routing_flags += 128

        return routing_word, routing_flags
