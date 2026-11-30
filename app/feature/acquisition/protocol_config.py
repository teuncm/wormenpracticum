from dataclasses import dataclass, replace
from enum import IntEnum

from app.feature.acquisition.protocol_mapping import LOGICAL_CHANNEL_COUNT
from app.feature.nidaq.nidaq_constants import NI_DAQ_AGGREGATE_SAMPLE_RATE_HZ

SAMPLE_RATE_DIVIDERS = tuple(2**power for power in range(11))
STIMULATION_PAIR_REQUIRED = "Select exactly one + and one − stimulation pin."


class PinRole(IntEnum):
    OFF = 0
    RECORD = 1
    POSITIVE = 2
    NEGATIVE = 3


def _channel_set(selection: int | list[int]) -> set[int]:
    """Normalize a legacy scalar or a draft selection to zero-based channels."""
    channels = {selection} if isinstance(selection, int) else set(selection)
    return channels.intersection(range(LOGICAL_CHANNEL_COUNT))


def _channel_selection(channels: set[int]) -> int | list[int]:
    """Keep the legacy scalar format whenever exactly one channel is selected."""
    channels_in_order = sorted(channels)
    return channels_in_order[0] if len(channels_in_order) == 1 else channels_in_order


@dataclass
class ProtocolConfig:
    """Configuration for the protocol stage."""

    positive_channel: int | list[int]
    negative_channel: int | list[int]
    selected_pins: list[int]
    sample_rate_divider: int

    def __init__(
        self,
        positive_channel: int | list[int],
        negative_channel: int | list[int],
        selected_pins: list[int],
        sample_rate_divider: int = 1,
    ):
        positive = _channel_set(positive_channel)
        negative = _channel_set(negative_channel) - positive
        self.positive_channel = _channel_selection(positive)
        self.negative_channel = _channel_selection(negative)
        self.selected_pins = sorted(
            set(selected_pins).intersection(range(1, LOGICAL_CHANNEL_COUNT + 1))
            - {channel + 1 for channel in positive | negative}
        )
        # Keep older saved dividers within the supported powers of two.
        self.sample_rate_divider = next(
            (
                divider
                for divider in SAMPLE_RATE_DIVIDERS
                if divider >= sample_rate_divider
            ),
            SAMPLE_RATE_DIVIDERS[-1],
        )

    @property
    def max_sample_rate_hz(self) -> float | None:
        """Divide the aggregate input capacity among pins assigned to Record."""
        if not self.selected_pins:
            return None
        return NI_DAQ_AGGREGATE_SAMPLE_RATE_HZ / len(self.selected_pins)

    @property
    def sample_rate_hz(self) -> float | None:
        """Return the requested per-pin rate after applying the divider."""
        maximum = self.max_sample_rate_hz
        return maximum / self.sample_rate_divider if maximum is not None else None

    @property
    def stimulation_pair(self) -> tuple[int, int] | None:
        """Return one-based pins when the draft can be routed by the hardware."""
        positive, negative = self.positive_channel, self.negative_channel
        if isinstance(positive, int) and isinstance(negative, int):
            return positive + 1, negative + 1
        return None

    @property
    def recording_error(self) -> str | None:
        """Explain what needs to change before this assignment can be recorded."""
        if self.stimulation_pair is None:
            return STIMULATION_PAIR_REQUIRED
        if not self.selected_pins:
            return "Select at least one recording pin."
        return None

    def pin_role(self, pin: int) -> PinRole:
        """Report the assignment of a one-based pin."""
        if pin - 1 in _channel_set(self.positive_channel):
            return PinRole.POSITIVE
        if pin - 1 in _channel_set(self.negative_channel):
            return PinRole.NEGATIVE
        return PinRole.RECORD if pin in self.selected_pins else PinRole.OFF

    def with_pin_role(self, pin: int, role: PinRole) -> "ProtocolConfig":
        """Change only the requested pin, including when routing is incomplete."""
        channel = pin - 1
        positive = _channel_set(self.positive_channel) - {channel}
        negative = _channel_set(self.negative_channel) - {channel}
        recorded = set(self.selected_pins) - {pin}

        if role == PinRole.POSITIVE:
            positive.add(channel)
        elif role == PinRole.NEGATIVE:
            negative.add(channel)
        elif role == PinRole.RECORD:
            recorded.add(pin)

        return replace(
            self,
            positive_channel=_channel_selection(positive),
            negative_channel=_channel_selection(negative),
            selected_pins=sorted(recorded),
        )

    def with_all_recording_pins(self, enabled: bool) -> "ProtocolConfig":
        pins = list(range(1, LOGICAL_CHANNEL_COUNT + 1)) if enabled else []
        return replace(self, selected_pins=pins)
