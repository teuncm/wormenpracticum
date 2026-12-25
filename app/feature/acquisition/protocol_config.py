from collections.abc import Iterable
from dataclasses import dataclass, replace
from enum import IntEnum

from app.feature.acquisition.protocol_mapping import LOGICAL_CHANNEL_COUNT
from app.feature.nidaq.nidaq_constants import NI_DAQ_AGGREGATE_SAMPLE_RATE_HZ

# Older recordings can contain larger dividers than the Record tab offers.
SAMPLE_RATE_DIVIDERS = tuple(2**power for power in range(11))
RECORDING_DIVIDERS = tuple(d for d in SAMPLE_RATE_DIVIDERS if d <= 128)
STIMULATION_PAIR_REQUIRED = "Select exactly one + and one − stimulation pin."


class PinRole(IntEnum):
    OFF = 0
    RECORD = 1
    POSITIVE = 2
    NEGATIVE = 3


def _channel_set(selection: int | Iterable[int]) -> set[int]:
    """Normalize a legacy scalar or a draft selection to zero-based channels."""
    channels = {selection} if isinstance(selection, int) else set(selection)
    return channels.intersection(range(LOGICAL_CHANNEL_COUNT))


def _channel_selection(channels: set[int]) -> int | tuple[int, ...]:
    """Keep the legacy scalar format whenever exactly one channel is selected."""
    channels_in_order = tuple(sorted(channels))
    return channels_in_order[0] if len(channels_in_order) == 1 else channels_in_order


@dataclass(frozen=True)
class ProtocolConfig:
    """Configuration for the protocol stage. Immutable, so it can be shared without copies."""

    positive_channel: int | tuple[int, ...]
    negative_channel: int | tuple[int, ...]
    selected_pins: tuple[int, ...]
    sample_rate_divider: int
    hold_negative_at_zero: bool

    def __init__(
        self,
        positive_channel: int | Iterable[int],
        negative_channel: int | Iterable[int],
        selected_pins: Iterable[int],
        sample_rate_divider: int = 1,
        hold_negative_at_zero: bool = False,
    ):
        if not isinstance(hold_negative_at_zero, bool):
            raise TypeError("Negative output mode must be a boolean.")
        positive = _channel_set(positive_channel)
        negative = _channel_set(negative_channel) - positive
        # Keep older saved dividers within the supported powers of two.
        divider = next(
            (
                divider
                for divider in SAMPLE_RATE_DIVIDERS
                if divider >= sample_rate_divider
            ),
            SAMPLE_RATE_DIVIDERS[-1],
        )
        values = {
            "positive_channel": _channel_selection(positive),
            "negative_channel": _channel_selection(negative),
            "selected_pins": tuple(
                sorted(set(selected_pins).intersection(range(1, LOGICAL_CHANNEL_COUNT + 1)))
            ),
            "sample_rate_divider": divider,
            "hold_negative_at_zero": hold_negative_at_zero,
        }
        for name, value in values.items():
            object.__setattr__(self, name, value)

    def for_recording(self) -> "ProtocolConfig":
        """Copy the editable protocol without altering historical recording settings."""
        return replace(self, sample_rate_divider=min(self.sample_rate_divider, RECORDING_DIVIDERS[-1]))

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

    def stimulation_role(self, pin: int) -> PinRole:
        """Return the polarity independently of whether this pin is measured."""
        if pin - 1 in _channel_set(self.positive_channel):
            return PinRole.POSITIVE
        if pin - 1 in _channel_set(self.negative_channel):
            return PinRole.NEGATIVE
        return PinRole.OFF

    def with_stimulation_role(self, pin: int, role: PinRole) -> "ProtocolConfig":
        """Move a polarity or swap the two electrodes in one protocol update."""
        if not 1 <= pin <= LOGICAL_CHANNEL_COUNT:
            raise ValueError("Invalid stimulation pin.")
        if role not in (PinRole.POSITIVE, PinRole.NEGATIVE):
            raise ValueError("Invalid stimulation polarity.")

        channel = pin - 1
        positive = role == PinRole.POSITIVE
        previous = self.positive_channel if positive else self.negative_channel
        opposite = self.negative_channel if positive else self.positive_channel

        # Older drafts may have several pins of one polarity. Moving one of
        # them should leave any remaining opposite electrode in place.
        remaining = _channel_set(opposite)
        if channel in remaining:
            remaining.remove(channel)
            if not remaining and isinstance(previous, int):
                remaining.add(previous)

        other = _channel_selection(remaining)
        return replace(
            self,
            positive_channel=channel if positive else other,
            negative_channel=other if positive else channel,
        )

    def with_recording_pin(self, pin: int, enabled: bool) -> "ProtocolConfig":
        """Toggle an input without changing the stimulation routing."""
        recorded = set(self.selected_pins)
        if enabled:
            recorded.add(pin)
        else:
            recorded.discard(pin)
        return replace(self, selected_pins=recorded)

    def with_recording_pins_by_stimulation(self, *, stimulated: bool) -> "ProtocolConfig":
        """Record either the stimulated pins or their complement, preserving polarity."""
        assigned = _channel_set(self.positive_channel) | _channel_set(self.negative_channel)
        pins = [
            channel + 1 for channel in range(LOGICAL_CHANNEL_COUNT)
            if (channel in assigned) == stimulated
        ]
        return replace(self, selected_pins=pins)

    def with_all_recording_pins(self, enabled: bool) -> "ProtocolConfig":
        pins = list(range(1, LOGICAL_CHANNEL_COUNT + 1)) if enabled else []
        return replace(self, selected_pins=pins)
