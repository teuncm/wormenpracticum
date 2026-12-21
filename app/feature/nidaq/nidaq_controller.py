from dataclasses import asdict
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
    NI_DAQ_UNAVAILABLE_STATUS,
)
from app.shared.recording_metadata import build_recording_metadata


class NidaqController:
    def __init__(self, nidaq_model, app_model):
        self.nidaq_model = nidaq_model
        self.app_model = app_model

    def execute(self):
        """Send all stimulus steps in one buffer and record on the shared clock."""
        if self.nidaq_model.device_name is None:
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
        waveform, ts = generator.sample_all(sr_hz=sr)

        waveform = np.ascontiguousarray(np.ravel(waveform), dtype=np.float64)
        n_samples = waveform.size
        if n_samples != plan.samples:
            raise ValueError("Generated buffer length differs from the planned capture.")

        timeout = n_samples / sr + 2.0

        recording_config = {
            "stim_config": generator.config.to_dict(),
            "protocol_config": asdict(protocol),
        }
        recording_metadata = build_recording_metadata(
            self.nidaq_model.device_name,
            sample_rate_hz=sr,
            samples_per_stimulus=generator.config.stim.n_samples(sr),
            stimulus_count=len(generator.stims),
            total_samples=n_samples,
            recorded_pins=recorded_pins,
        )

        # Store the sampled command before any later change to generator behavior.
        recording_metadata["pin_spacing_mm"] = self.app_model.analysis.pin_spacing_mm
        steps = waveform.reshape(len(generator.stims), -1)
        peaks = np.maximum(steps.max(axis=1), -steps.min(axis=1))
        if not np.isfinite(peaks).all() or peaks.max() > NI_DAQ_MAX_OUTPUT_V:
            raise ValueError(f"Stimulus must stay within ±{NI_DAQ_MAX_OUTPUT_V:g} V.")
        recording_metadata["stimulus_peak_voltages_v"] = peaks.tolist()

        routing_word, routing_flags = self.generate_routing_mask(*pair)

        with Task() as digital_output_task, Task() as ai_task, Task() as ao_task:
            digital_output_task.do_channels.add_do_chan(
                f"{self.nidaq_model.device_name}/port0"
            )
            digital_output_task.do_channels.add_do_chan(
                f"{self.nidaq_model.device_name}/port2"
            )

            # Scan only Record pins. The DAQ buffer and CSV use this same channel order.
            input_channels = ",".join(
                f"{self.nidaq_model.device_name}/ai{pin - 1}" for pin in recorded_pins
            )
            ai_task.ai_channels.add_ai_voltage_chan(
                input_channels,
                terminal_config=TerminalConfiguration.RSE,
            )

            # The two analog outputs carry opposite voltages for differential stimulation.
            ao_task.ao_channels.add_ao_voltage_chan(
                f"{self.nidaq_model.device_name}/ao0:1",
                min_val=-NI_DAQ_MAX_OUTPUT_V,
                max_val=NI_DAQ_MAX_OUTPUT_V,
            )

            ao_data = np.zeros((2, n_samples))
            ao_data[0, :] = waveform
            ao_data[1, :] = -waveform

            ai_data = np.zeros((len(recorded_pins), n_samples))

            # Analog output provides the clock for both tasks.
            ao_task.timing.cfg_samp_clk_timing(
                rate=sr,
                sample_mode=AcquisitionType.FINITE,
                samps_per_chan=n_samples,
            )

            ai_task.timing.cfg_samp_clk_timing(
                # NI-DAQ interprets this rate as an upper bound for an external clock.
                rate=sr,
                source=f"/{self.nidaq_model.device_name}/ao/SampleClock",
                sample_mode=AcquisitionType.FINITE,
                samps_per_chan=n_samples,
            )

            ai_task.triggers.start_trigger.cfg_dig_edge_start_trig(
                f"/{self.nidaq_model.device_name}/ao/StartTrigger"
            )

            # Reserve only on Record. Check routes, clock and buffer allocation
            # before changing the stimulation routing or starting either clock.
            ao_task.out_stream.output_buf_size = n_samples
            for mode in (TaskMode.TASK_VERIFY, TaskMode.TASK_RESERVE):
                for task in (digital_output_task, ai_task, ao_task):
                    task.control(mode)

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
                number_of_samples_per_channel=n_samples,
                timeout=timeout,
            )

            ao_task.wait_until_done(timeout=timeout)

        df = pd.DataFrame(ai_data.T, columns=list(recording_metadata["column_to_pin"]))
        df.insert(0, "t_(s)", ts)
        self.app_model.update_recording(df, recording_metadata, recording_config)

    def run(self):
        """Use the most recent completed poll without blocking on another driver query."""
        if self.nidaq_model.device_name is None:
            raise RuntimeError(self.nidaq_model.device_status)
        self.execute()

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
