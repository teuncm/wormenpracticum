"""Check the exact finite recording size without materializing any waveforms."""

import ctypes
import os
from dataclasses import dataclass

from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.stimulus.stimulus_generator import StimulusGenerator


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
    """Both output channels and every input share one clock and sample count."""

    pins: int
    rate: float
    samples: int

    @classmethod
    def from_config(cls, protocol: ProtocolConfig, generator: StimulusGenerator):
        rate = protocol.sample_rate_hz or 0.0
        # The generator quantizes each step independently before concatenation.
        count = (
            generator.config.stim.n_samples(rate) * len(generator.stims) if rate else 0
        )
        return cls(len(protocol.selected_pins), rate, count)

    @property
    def buffer_bytes(self) -> int:
        # Minimum float64 storage for timestamps, waveform, two outputs and inputs.
        return 8 * self.samples * (4 + self.pins)

    def capacity_error(self) -> str | None:
        """Check host transfer limits. The onboard FIFO streams during capture."""
        # DAQmx uses signed int32 samples/channel and uint32 input array length.
        if self.samples >= 2**31 or self.samples * self.pins >= 2**32:
            return "Buffer exceeds DAQmx transfer limits. Shorten the design or increase the divider."

        available = available_memory()
        if available is not None and self.buffer_bytes > available:
            return f"Buffer too large for available RAM ({available / 2**20:.1f} MiB). Shorten the design or increase the divider."
        return None

    def error(self, limits: DeviceLimits | None) -> str | None:
        if not self.pins:
            return "Select at least one recording pin."
        if limits:
            maximum = limits.input_limit(self.pins)
            if self.rate > maximum or self.rate > limits.ao_max:
                source = "input" if maximum <= limits.ao_max else "output"
                return f"Sample rate exceeds the {source} limit. Increase the divider."
            if self.rate < max(limits.ai_min, limits.ao_min):
                return "Sample rate too low. Decrease the divider."
        if not self.samples:
            return "The stimulus buffer must contain samples. Increase the duration or rate."
        if self.samples < 2:
            return "Buffered output needs at least two samples. Increase the duration or rate."

        return self.capacity_error()

    def details(self, limits: DeviceLimits | None) -> str:
        """Show per-pin rates and total memory in the recording panel."""
        if not self.pins:
            return ""
        lines = [f"{self.pins} inputs · {self.rate:,.2f} S/s per pin"]
        if limits:
            lines.append(
                f"Max input {limits.input_limit(self.pins):,.2f} S/s per pin"
                f" · output {limits.ao_max:,.2f} S/s"
            )
        lines.append(
            f"{self.samples:,} samples/channel · {self.samples / self.rate:.4g} s"
        )
        lines.append(f"Buffer ≥ {self.buffer_bytes / 2**20:,.2f} MiB")
        return "\n".join(lines)
