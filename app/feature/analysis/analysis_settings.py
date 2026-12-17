"""Analysis choices that determine the results of a recording."""

from dataclasses import dataclass, field

from app.feature.analysis.display_selection import parse_display_selection
from app.feature.analysis.stimulus_peaks import Measurement
from app.feature.filter.filter_config import FilterConfig
from app.shared.constants import DEFAULT_FILTER_CONFIG
from app.shared.settings_schema import decode_filters, encode_filters, number

DEFAULT_MEASUREMENTS = {
    "io": Measurement.ABSOLUTE,
    "speed": Measurement.MAXIMUM,
    "tetanus": Measurement.MAXIMUM,
}


@dataclass(frozen=True)
class DetectionSettings:
    measurement: Measurement
    start_ms: float | None = None
    end_ms: float | None = None

    def __post_init__(self):
        # Reversed bounds intentionally reproduce a peakless plot.
        for value in (self.start_ms, self.end_ms):
            if value is not None:
                number(value, "Detection bound", minimum=0)


@dataclass(frozen=True)
class AnalysisSettings:
    filters: FilterConfig = DEFAULT_FILTER_CONFIG
    pins: str = ""
    stimuli: str = ""
    detection: dict[str, DetectionSettings] = field(
        default_factory=lambda: {
            name: DetectionSettings(mode) for name, mode in DEFAULT_MEASUREMENTS.items()
        }
    )

    def to_dict(self) -> dict:
        return {
            "filters": encode_filters(self.filters),
            "pins": self.pins,
            "stimuli": self.stimuli,
            "detection": {
                key: {
                    "measurement": item.measurement.name.lower(),
                    "start_ms": item.start_ms,
                    "end_ms": item.end_ms,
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
            detection[name] = DetectionSettings(mode, item["start_ms"], item["end_ms"])
        return cls(
            decode_filters(data["filters"]), data["pins"], data["stimuli"], detection
        )
