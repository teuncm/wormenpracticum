"""The design and protocol a recording was made with, independent of later edits."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass

from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.stimulus.stimulus_config import StimulusConfig

_KEYS = {"stim_config", "protocol_config"}


@dataclass(frozen=True)
class RecordedSetup:
    """Immutable, so the model can share it with every view without copying."""

    design: StimulusConfig | None = None
    protocol: ProtocolConfig | None = None

    def __post_init__(self):
        if self.design is not None and not isinstance(self.design, StimulusConfig):
            raise TypeError("The recorded design must be a StimulusConfig.")
        if self.protocol is not None and not isinstance(self.protocol, ProtocolConfig):
            raise TypeError("The recorded protocol must be a ProtocolConfig.")

    @classmethod
    def coerce(cls, value: "RecordedSetup | Mapping | None") -> "RecordedSetup":
        """Accept the JSON-style form used by simulations at the model boundary."""
        if value is None:
            return cls()
        if isinstance(value, RecordedSetup):
            return value
        return cls.from_dict(value)

    @classmethod
    def from_dict(cls, config: Mapping) -> "RecordedSetup":
        """Decode {"stim_config": ..., "protocol_config": ...} once, at the boundary."""
        if not isinstance(config, Mapping):
            raise TypeError("Recording configuration must be an object.")
        if unknown := set(config) - _KEYS:
            raise ValueError(f"Unknown recording configuration: {', '.join(sorted(unknown))}.")
        design = config.get("stim_config")
        protocol = config.get("protocol_config")
        return cls(
            StimulusConfig.from_dict(design) if design is not None else None,
            ProtocolConfig(**protocol) if protocol is not None else None,
        )

    def to_dict(self) -> dict:
        """Return the JSON-style form, for display and simulations."""
        config = {}
        if self.design is not None:
            config["stim_config"] = self.design.to_dict()
        if self.protocol is not None:
            protocol = asdict(self.protocol)
            protocol["selected_pins"] = list(protocol["selected_pins"])
            for key in ("positive_channel", "negative_channel"):
                if isinstance(protocol[key], tuple):
                    protocol[key] = list(protocol[key])
            config["protocol_config"] = protocol
        return config
