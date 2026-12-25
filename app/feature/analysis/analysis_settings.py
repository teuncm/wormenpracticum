"""Analysis choices that determine the results of a recording."""

from dataclasses import dataclass, field
from typing import NamedTuple

from app.feature.analysis.analysis_names import Analysis
from app.feature.analysis.display_selection import parse_display_selection
from app.feature.analysis.stimulus_peaks import Measurement
from app.feature.filter.filter_config import FilterConfig
from app.shared.constants import DEFAULT_FILTER_CONFIG
from app.shared.settings_schema import decode_filters, encode_filters, number

DEFAULT_MEASUREMENTS = {
    Analysis.IO: Measurement.ABSOLUTE,
    Analysis.SPEED: Measurement.MAXIMUM,
    Analysis.TETANUS: Measurement.MAXIMUM,
}


class DetectionBounds(NamedTuple):
    """Stimulus-local times in milliseconds, including incomplete or reversed edits."""

    start_ms: float | None = None
    end_ms: float | None = None

    def validate(self) -> None:
        # Reversed bounds intentionally reproduce a peakless plot.
        for value in self:
            if value is not None:
                number(value, "Detection bound", minimum=0)

    @property
    def can_detect(self) -> bool:
        return (
            self.start_ms is not None
            and self.end_ms is not None
            and self.start_ms <= self.end_ms
        )


@dataclass(frozen=True)
class Threshold:
    """Keep the signed voltage when thresholding is switched off."""

    enabled: bool = False
    voltage_v: float = 0.01

    def __post_init__(self):
        if not isinstance(self.enabled, bool):
            raise TypeError("Threshold enabled must be a boolean.")
        number(self.voltage_v, "Detection threshold")


@dataclass(frozen=True)
class DetectionSettings:
    measurement: Measurement
    start_ms: float | None = None
    end_ms: float | None = None
    threshold: Threshold = Threshold()

    def __post_init__(self):
        DetectionBounds(self.start_ms, self.end_ms).validate()


@dataclass(frozen=True)
class AnalysisSettings:
    filters: FilterConfig = DEFAULT_FILTER_CONFIG
    pins: str = ""
    stimuli: str = ""
    detection: dict[Analysis, DetectionSettings] = field(
        default_factory=lambda: {
            name: DetectionSettings(mode) for name, mode in DEFAULT_MEASUREMENTS.items()
        }
    )

    focused_pin: int | None = None
    focused_stimulus: int | None = None

    def __post_init__(self):
        for value in (self.focused_pin, self.focused_stimulus):
            if value is not None and (type(value) is not int or value < 1):
                raise ValueError("Focused pin and stimulus numbers must be positive integers.")

    def to_dict(self) -> dict:
        return {
            "filters": encode_filters(self.filters),
            "pins": self.pins,
            "stimuli": self.stimuli,
            "focused_pin": self.focused_pin,
            "focused_stimulus": self.focused_stimulus,
            "detection": {
                key: {
                    "measurement": item.measurement.name.lower(),
                    "start_ms": item.start_ms,
                    "end_ms": item.end_ms,
                    "threshold_enabled": item.threshold.enabled,
                    "threshold_v": item.threshold.voltage_v,
                }
                for key, item in self.detection.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict) -> "AnalysisSettings":
        for key in ("pins", "stimuli"):
            if not isinstance(data[key], str):
                raise TypeError(f"Invalid {key} selection.")
            parse_display_selection(data[key], (), strict=False)

        detection = {}
        for name in DEFAULT_MEASUREMENTS:
            item = data["detection"][name]
            mode = Measurement[str(item["measurement"]).upper()]
            threshold = Threshold(item.get("threshold_enabled", False), item.get("threshold_v", 0.01))
            detection[name] = DetectionSettings(mode, item["start_ms"], item["end_ms"], threshold)
        return cls(
            decode_filters(data["filters"]), data["pins"], data["stimuli"], detection,
            data.get("focused_pin"), data.get("focused_stimulus"),
        )
