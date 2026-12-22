"""Check the exact finite recording size without materializing any waveforms."""

import ctypes
import os
from dataclasses import dataclass
from itertools import pairwise

from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.nidaq.nidaq_constants import (
    NI_DAQ_AGGREGATE_SAMPLE_RATE_HZ,
    NI_DAQ_STIMULATION_RATE_HZ,
)
from app.feature.stimulus.stimulus_generator import StimulusGenerator
from app.shared.formatting import format_sample_rate


def available_memory() -> int | None:
    """Return available physical bytes when the operating system reports them."""
    if os.name == "nt":
        # MEMORYSTATUSEX has two DWORDs followed by seven 64-bit counters.
        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_uint32),
                ("load", ctypes.c_uint32),
                ("total", ctypes.c_uint64),
                ("available", ctypes.c_uint64),
                ("remaining", ctypes.c_uint64 * 5),
            ]

        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status.available
        return None

    try:
        pages = os.sysconf("SC_AVPHYS_PAGES")
        return pages * os.sysconf("SC_PAGE_SIZE") if pages > 0 else None
    except (ValueError, OSError):
        return None


@dataclass(frozen=True)
class DeviceLimits:
    """Clock capabilities of the physical device selected by discovery."""

    ai_single: float
    ai_aggregate: float
    ai_min: float
    ao_max: float
    ao_min: float

    def input_limit(self, pins: int) -> float:
        return self.ai_single if pins == 1 else self.ai_aggregate / pins


@dataclass(frozen=True)
class CapturePlan:
    """Plan a continuous stimulus train and the scans that cover its duration."""

    pins: int
    rate: float
    output_step: int
    count: int
    ticks_per_scan: int

    @classmethod
    def from_config(cls, protocol: ProtocolConfig, generator: StimulusGenerator):
        pins = len(protocol.selected_pins)
        # Both NI clocks divide the same timebase. Keep scan edges in integer
        # output ticks so a fractional scan per step never accumulates drift.
        ticks = NI_DAQ_STIMULATION_RATE_HZ // NI_DAQ_AGGREGATE_SAMPLE_RATE_HZ
        return cls(
            pins,
            protocol.sample_rate_hz or 0.0,
            generator.config.stim.n_samples(NI_DAQ_STIMULATION_RATE_HZ),
            len(generator.stims),
            ticks * pins * protocol.sample_rate_divider,
        )

    @property
    def output_samples(self) -> int:
        return self.output_step * self.count

    def _scan_boundary(self, step: int) -> int:
        """Index of the first scan at or after this stimulus boundary."""
        if not self.ticks_per_scan:
            return 0
        return -(-step * self.output_step // self.ticks_per_scan)

    @property
    def samples(self) -> int:
        return self._scan_boundary(self.count)

    @property
    def samples_per_stimulus(self) -> int | list[int]:
        """Keep the original scalar representation for equally sized windows."""
        if not self.ticks_per_scan or not self.count:
            return 0
        if self.output_step % self.ticks_per_scan == 0:
            return self.output_step // self.ticks_per_scan
        edges = [self._scan_boundary(i) for i in range(self.count + 1)]
        sizes = [end - start for start, end in pairwise(edges)]
        return sizes[0] if len(set(sizes)) == 1 else sizes

    @property
    def buffer_bytes(self) -> int:
        # Float64 input channels and timestamps, plus two independent AO arrays.
        return 8 * (self.samples * (1 + self.pins) + 2 * self.output_samples)

    def capacity_error(self, *, output_only: bool = False) -> str | None:
        """Check the command alone for previews and both buffers for capture."""
        # DAQmx uses signed int32 samples/channel and uint32 input array length.
        if self.output_samples >= 2**31:
            return "Stimulus buffer exceeds DAQmx transfer limits. Shorten the design."
        if not output_only and (
            self.samples >= 2**31 or self.samples * self.pins >= 2**32
        ):
            return "Input buffer exceeds DAQmx transfer limits. Increase the divider."

        required = 2 * 8 * self.output_samples if output_only else self.buffer_bytes
        available = available_memory()
        if available is not None and required > available:
            return f"Buffer too large for available RAM ({available / 2**20:.1f} MiB). Shorten the design."
        return None

    def error(self, limits: DeviceLimits | None) -> str | None:
        if not self.pins:
            return "Select at least one recording pin."
        if limits:
            if self.rate > limits.input_limit(self.pins):
                return "Sample rate exceeds the input limit. Increase the divider."
            if self.rate < limits.ai_min:
                return "Input sample rate too low. Decrease the divider."
            if not limits.ao_min <= NI_DAQ_STIMULATION_RATE_HZ <= limits.ao_max:
                rate = format_sample_rate(NI_DAQ_STIMULATION_RATE_HZ)
                return f"Device output limits do not support {rate} stimulation."

        if not self.output_samples:
            return "The stimulus buffer must contain samples. Increase the duration."
        if self.samples < 2:
            return "Recording needs at least two samples. Increase duration or decrease the divider."
        # For equal-length stimuli the scan counts differ by at most one.
        # A short train can still cover every step even below one scan per step on average.
        if self.samples < self.count:
            return (
                f"Only {self.samples} recorded samples per pin for {self.count} stimuli. "
                "Decrease the recording divider to capture every stimulus."
            )
        return self.capacity_error()

    def details(self, limits: DeviceLimits | None) -> str:
        """Show separate input and output rates and host buffer requirements."""
        lines = []
        if self.pins:
            lines.append(f"{self.pins} inputs · {format_sample_rate(self.rate)} per pin")
            if limits:
                lines.append(
                    f"Max input {format_sample_rate(limits.input_limit(self.pins))} per pin"
                )
            lines.append(
                f"{self.samples:,} samples/channel · {self.samples / self.rate:.4g} s"
            )
        lines.append(
            f"Stimulation · fixed {format_sample_rate(NI_DAQ_STIMULATION_RATE_HZ)}"
            f" · {self.output_samples:,} samples"
        )
        lines.append(f"Buffer ≥ {self.buffer_bytes / 2**20:,.2f} MiB")
        return "\n".join(lines)
