"""Versioned JSON representations shared by presets and recordings."""

from dataclasses import asdict, dataclass
from math import isfinite

from app.feature.acquisition.protocol_config import SAMPLE_RATE_DIVIDERS, ProtocolConfig
from app.feature.acquisition.protocol_mapping import LOGICAL_CHANNEL_COUNT
from app.feature.filter.filter_config import FilterConfig
from app.feature.stimulus.pulse import Pulse
from app.feature.stimulus.stimulus_config import StimulusConfig

SCHEMA_VERSION = 1


def check_version(document: dict) -> None:
    version = document.get("schema_version")
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported schema version {version!r}. Expected {SCHEMA_VERSION}."
        )


def number(value: float, name: str, *, minimum: float | None = None) -> float:
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError(f"{name} must be a finite number.")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be at least {minimum}.")
    return value


@dataclass(frozen=True)
class PulseSettings:
    amplitude_v: float
    start_s: float
    duration_s: float
    amplitude_step_v: float
    start_step_s: float
    duration_step_s: float
    is_monophasic: bool

    def to_pulse(self) -> Pulse:
        for name, value in vars(self).items():
            if name != "is_monophasic":
                number(value, name)
        if type(self.is_monophasic) is not bool:
            raise ValueError("Invalid pulse polarity mode.")
        return Pulse(
            amp_v=self.amplitude_v,
            start_s=self.start_s,
            dur_s=self.duration_s,
            step_amp_v=self.amplitude_step_v,
            step_start_s=self.start_step_s,
            step_dur_s=self.duration_step_s,
            is_monophasic=self.is_monophasic,
        )


def encode_design(design: StimulusConfig) -> dict:
    return {
        "duration_s": design.stim.dur_s,
        "voltage_limit_v": design.limit_v,
        "stimulus_count": design.n_steps,
        "pulses": [
            asdict(
                PulseSettings(
                    p.amp_v,
                    p.start_s,
                    p.dur_s,
                    p.step_amp_v,
                    p.step_start_s,
                    p.step_dur_s,
                    p.is_monophasic,
                )
            )
            for p in design.stim.pulses
        ],
    }


def decode_design(data: dict) -> StimulusConfig:
    duration = number(data["duration_s"], "Stimulus duration")
    limit = number(data["voltage_limit_v"], "Voltage limit")
    count = data["stimulus_count"]
    if duration <= 0 or limit <= 0 or type(count) is not int or count < 1:
        raise ValueError("Invalid stimulus duration, voltage limit or stimulus count.")
    if not isinstance(data["pulses"], list):
        raise TypeError("Design pulses must be a list.")
    return StimulusConfig(
        duration, limit, [PulseSettings(**p).to_pulse() for p in data["pulses"]], count
    )


def _shift_pins(value: int | list[int], offset: int) -> int | list[int]:
    """Keep incomplete protocol drafts editable while numbering all saved pins from 1."""
    if isinstance(value, (list, tuple)):
        return [pin + offset for pin in value]
    return value + offset


def encode_protocol(protocol: ProtocolConfig) -> dict:
    return {
        "positive_pin": _shift_pins(protocol.positive_channel, 1),
        "negative_pin": _shift_pins(protocol.negative_channel, 1),
        "hold_negative_at_zero": protocol.hold_negative_at_zero,
        "recording_pins": list(protocol.selected_pins),
        "sample_rate_divider": protocol.sample_rate_divider,
    }


def decode_protocol(data: dict) -> ProtocolConfig:
    positive, negative = data["positive_pin"], data["negative_pin"]
    recorded = data["recording_pins"]
    divider = data["sample_rate_divider"]
    if type(divider) is not int or divider not in SAMPLE_RATE_DIVIDERS:
        raise ValueError("Invalid sample rate divider.")
    if not isinstance(recorded, list):
        raise TypeError("Recording pins must be a list.")

    # Polarities are mutually exclusive. Either polarity may also be measured.
    stimulation = []
    for value in (positive, negative):
        stimulation.extend(value if isinstance(value, list) else [value])
    for pins in (stimulation, recorded):
        if any(type(pin) is not int or not 1 <= pin <= LOGICAL_CHANNEL_COUNT for pin in pins):
            raise ValueError(f"Pin numbers must be between 1 and {LOGICAL_CHANNEL_COUNT}.")
        if len(set(pins)) != len(pins):
            raise ValueError("A pin may appear only once in each pin group.")

    return ProtocolConfig(
        _shift_pins(positive, -1), _shift_pins(negative, -1), recorded, divider,
        hold_negative_at_zero=data.get("hold_negative_at_zero", False),
    )


def encode_filters(config: FilterConfig) -> dict:
    settings = asdict(config)
    settings["median_correction"] = settings.pop("remove_dc_offset")
    return settings


def decode_filters(data: dict) -> FilterConfig:
    settings = dict(data)
    settings["remove_dc_offset"] = settings.pop("median_correction")
    for key in ("remove_dc_offset", "invert_polarity", "suppress_50hz"):
        if type(settings[key]) is not bool:
            raise ValueError(f"{key} must be a boolean.")
    for key in ("low_pass_cutoff_hz", "high_pass_cutoff_hz", "gaussian_sigma_ms"):
        number(settings[key], key, minimum=0)
    if settings["gaussian_sigma_ms"] > 10:
        raise ValueError("Gaussian smoothing cannot exceed 10 ms.")
    if settings["low_pass_cutoff_hz"] and settings["gaussian_sigma_ms"]:
        raise ValueError("Choose only one smoothing method.")
    return FilterConfig(**settings)
