"""One versioned recording format for DAQ data, standalone metadata and simulations."""

import getpass
import tomllib
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from functools import cache
from pathlib import Path

from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.analysis.analysis_settings import AnalysisSettings
from app.feature.analysis.recording_layout import RecordingLayout
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.shared.recording_metadata import (
    RecordingMetadata,
    recording_duration_s,
)
from app.shared.settings_schema import (
    SCHEMA_VERSION,
    check_version,
    decode_design,
    decode_protocol,
    encode_design,
    encode_protocol,
)


@cache
def software_version() -> str:
    """Read the same project version in development and the bundled application."""
    with (Path(__file__).resolve().parents[2] / "pyproject.toml").open("rb") as source:
        return tomllib.load(source)["project"]["version"]


@dataclass(frozen=True)
class FileDetails:
    data_file: str
    metadata_file: str
    saved_at: str
    saved_by: str
    software_version: str

    def __post_init__(self):
        if not all(isinstance(value, str) and value for value in vars(self).values()):
            raise ValueError("Invalid metadata file details.")
        datetime.fromisoformat(self.saved_at)

    @classmethod
    def current(cls, csv_name: str, json_name: str) -> "FileDetails":
        return cls(
            csv_name,
            json_name,
            datetime.now().astimezone().isoformat(),
            getpass.getuser(),
            software_version(),
        )


@dataclass(frozen=True)
class RecordingDocument:
    file: FileDetails
    recording: RecordingMetadata
    design: StimulusConfig | None
    protocol: ProtocolConfig | None
    analysis: AnalysisSettings
    simulation: dict | None = None

    def __post_init__(self):
        if self.simulation is not None and not isinstance(self.simulation, dict):
            raise ValueError("Simulation settings must be an object.")
        if (
            self.design
            and self.recording.stimulus_count is not None
            and self.design.n_steps != self.recording.stimulus_count
        ):
            raise ValueError("Design and recording stimulus counts differ.")

    @property
    def metadata(self) -> dict:
        """Expose file and recording facts to the preview and recording layout."""
        details = asdict(self.file) | self.recording.to_dict()
        if self.simulation is not None:
            details["simulation"] = self.simulation
        return details

    @property
    def config(self) -> dict:
        config = {}
        if self.design is not None:
            config["stim_config"] = self.design.to_dict()
        if self.protocol is not None:
            config["protocol_config"] = asdict(self.protocol)
        return config

    def to_dict(self) -> dict:
        document = {
            "schema_version": SCHEMA_VERSION,
            "file": asdict(self.file),
            "recording": self.recording.to_dict(),
            "design": encode_design(self.design) if self.design else None,
            "protocol": encode_protocol(self.protocol) if self.protocol else None,
            "analysis": self.analysis.to_dict(),
        }
        if self.simulation is not None:
            document["simulation"] = self.simulation
        return document

    @classmethod
    def from_dict(cls, data: dict, row_count: int | None = None) -> "RecordingDocument":
        check_version(data)
        recording = RecordingMetadata(**data["recording"])
        if row_count is not None and recording.total_samples != row_count:
            raise ValueError("Sample count does not match the loaded recording.")
        return cls(
            FileDetails(**data["file"]),
            recording,
            decode_design(data["design"]) if data["design"] is not None else None,
            decode_protocol(data["protocol"]) if data["protocol"] is not None else None,
            AnalysisSettings.from_dict(data["analysis"]),
            data.get("simulation"),
        )

    @classmethod
    def capture(
        cls,
        file: FileDetails,
        metadata: dict,
        layout: RecordingLayout,
        analysis: AnalysisSettings,
        total_samples: int,
        rate: float | None,
    ) -> "RecordingDocument":
        """Use the recorded configuration, never the current Design or Record controls."""
        facts = {
            f.name: metadata[f.name]
            for f in fields(RecordingMetadata)
            if f.name in metadata
        }
        facts["total_samples"] = total_samples
        if rate is not None:
            facts["sample_rate_hz"] = rate
            facts["duration_s"] = recording_duration_s(total_samples, rate)

        config = layout.config
        design = (
            StimulusConfig.from_dict(config["stim_config"])
            if "stim_config" in config
            else None
        )
        protocol = (
            ProtocolConfig(**config["protocol_config"])
            if "protocol_config" in config
            else None
        )
        if design and not layout.error and "stimulus_peak_voltages_v" not in facts:
            facts["stimulus_peak_voltages_v"] = list(layout.voltages)
        return cls(
            file,
            RecordingMetadata(**facts),
            design,
            protocol,
            analysis,
            metadata.get("simulation"),
        )
