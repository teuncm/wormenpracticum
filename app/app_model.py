import copy
from dataclasses import asdict, dataclass, field, replace
from enum import Flag, auto
from math import isclose, isfinite

import pandas as pd
from PySide6.QtCore import Signal

from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.analysis.analysis_model import AnalysisModel
from app.feature.analysis.analysis_settings import AnalysisSettings
from app.feature.analysis.recording_layout import RecordingLayout
from app.feature.filter.filter_config import FilterConfig
from app.feature.filter.filters import filter_recording
from app.feature.nidaq.nidaq_constants import NI_DAQ_MAX_OUTPUT_V
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.feature.stimulus.stimulus_generator import StimulusGenerator
from app.shared.constants import (
    DEFAULT_FILTER_CONFIG,
    DEFAULT_PROTOCOL_CONFIG,
    DEFAULT_STIMULUS_CONFIG,
)
from app.shared.model_updates import Model, model_update
from app.shared.recording_metadata import recording_sample_rate
from app.shared.recording_schema import RecordingDocument


class Change(Flag):
    """Sections affected by one committed operation."""

    STIMULUS = auto()
    PROTOCOL = auto()
    FILTER = auto()
    RECORDING = auto()
    LAYOUT = auto()
    SAMPLES = auto()
    SAVE_DETAILS = auto()
    ANALYSIS = auto()


@dataclass(frozen=True, eq=False)
class _Experiment:
    """Replace the entire snapshot before any synchronous Qt slot can run."""

    generator: StimulusGenerator
    protocol: ProtocolConfig
    filters: FilterConfig
    metadata: dict = field(default_factory=dict)
    config: dict = field(default_factory=dict)
    raw: pd.DataFrame | None = None
    filtered: pd.DataFrame | None = None
    rate_hz: float | None = None
    applied: FilterConfig | None = None


def _frame_snapshot(frame: pd.DataFrame | None) -> pd.DataFrame | None:
    """Pandas 3 copy-on-write isolates edits without duplicating sample buffers."""
    return frame.copy(deep=False) if frame is not None else None


class AppModel(Model):
    """Own the experiment. Only model methods may replace committed state."""

    # Multi-section subscribers receive one notification, even on import or reset.
    state_changed = Signal(object)
    stim_config_changed = Signal()
    protocol_config_changed = Signal()
    filter_config_changed = Signal()
    recording_changed = Signal()
    recording_layout_changed = Signal()
    filtered_data_changed = Signal()
    recording_metadata_changed = Signal(object)

    def __init__(self):
        super().__init__()
        self.analysis = AnalysisModel(self)
        self._layout: RecordingLayout | None = None
        self._state = _Experiment(
            StimulusGenerator(copy.deepcopy(DEFAULT_STIMULUS_CONFIG)),
            copy.deepcopy(DEFAULT_PROTOCOL_CONFIG),
            copy.deepcopy(DEFAULT_FILTER_CONFIG),
        )
        self._reset_save_points(self._state)

    def _reset_save_points(self, state: _Experiment) -> None:
        """A new experiment starts clean without keeping any old sample buffers."""
        self._raw_unsaved = False
        self._saved_design = state.generator.config
        self._saved_protocol = state.protocol
        self._saved_filters = state.filters
        self._saved_analysis = self.analysis.snapshot(DEFAULT_FILTER_CONFIG)

    def recording_settings(self) -> AnalysisSettings:
        """Only the filters that produced the plotted samples belong in the sidecar."""
        return self.analysis.snapshot(self.applied_filter_config or DEFAULT_FILTER_CONFIG)

    @property
    def has_unsaved_recording(self) -> bool:
        """Only writing the samples to CSV protects a newly acquired recording."""
        return self._raw_unsaved

    def unsaved_changes(self) -> Change:
        """Compare small settings snapshots so reverting an edit clears its warning."""
        changes = Change(0)
        if self._raw_unsaved:
            changes |= Change.RECORDING

        # The voltage limit is a separately persisted hardware preference.
        design = self.stim_config
        if (
            design.stim != self._saved_design.stim
            or design.n_steps != self._saved_design.n_steps
        ):
            changes |= Change.STIMULUS
        if self._state.protocol != self._saved_protocol:
            changes |= Change.PROTOCOL
        if self.filter_config != self._saved_filters:
            changes |= Change.FILTER

        if self._state.raw is not None:
            current = self.recording_settings()
            saved = self._saved_analysis
            if current.filters != saved.filters:
                changes |= Change.FILTER
            if current != replace(saved, filters=current.filters):
                changes |= Change.ANALYSIS
        return changes

    def mark_design_saved(self) -> None:
        self._saved_design = self.stim_config

    def mark_protocol_saved(self) -> None:
        """Protocol presets include the committed filter configuration."""
        self._saved_protocol = self._state.protocol
        self._saved_filters = self.filter_config

    @property
    def stim_generator(self) -> StimulusGenerator:
        return self._state.generator

    @property
    def stim_config(self) -> StimulusConfig:
        return self.stim_generator.config

    @property
    def protocol_config(self) -> ProtocolConfig:
        return copy.deepcopy(self._state.protocol)

    @property
    def filter_config(self) -> FilterConfig:
        return self._state.filters

    @property
    def experiment_config(self) -> dict:
        return copy.deepcopy(self._state.config)

    @property
    def experiment_metadata(self) -> dict:
        return copy.deepcopy(self._state.metadata)

    @property
    def raw_data_df(self) -> pd.DataFrame | None:
        return _frame_snapshot(self._state.raw)

    @property
    def filtered_data_df(self) -> pd.DataFrame | None:
        return _frame_snapshot(self._state.filtered)

    @property
    def recording_rate_hz(self) -> float | None:
        return self._state.rate_hz

    @property
    def applied_filter_config(self) -> FilterConfig | None:
        return self._state.applied

    def recording_layout(self) -> RecordingLayout:
        """Derive the shared analysis layout lazily from the current recording."""
        if self._layout is None:
            self._layout = RecordingLayout.from_recording(
                self._state.filtered, self._state.metadata, self.experiment_config
            )
        return self._layout

    def _commit(self, state: _Experiment, changes: Change) -> None:
        """Publish a complete snapshot before notifying any interested section."""
        if not changes:
            return

        # Invalidate before the first slot runs, regardless of connection order.
        if changes & (Change.RECORDING | Change.LAYOUT):
            self._layout = None
        self._state = state
        self.state_changed.emit(changes)
        if changes & Change.STIMULUS:
            self.stim_config_changed.emit()
        if changes & Change.PROTOCOL:
            self.protocol_config_changed.emit()
        if changes & Change.FILTER:
            self.filter_config_changed.emit()
        if changes & Change.RECORDING:
            self.recording_changed.emit()
        if changes & Change.LAYOUT:
            self.recording_layout_changed.emit()
        if changes & Change.SAMPLES:
            self.filtered_data_changed.emit()
        if changes & Change.SAVE_DETAILS:
            self.recording_metadata_changed.emit(copy.deepcopy(state.metadata))

    def export_state(self) -> dict:
        """Export editable experiment settings using the existing JSON keys."""
        return {
            "stim_config": self.stim_config.to_dict(),
            "protocol_config": asdict(self.protocol_config),
            "filter_config": asdict(self.filter_config),
        }

    @model_update
    def new_experiment(self) -> None:
        """Reset the design and recording together, retaining the user voltage limit."""
        design = DEFAULT_STIMULUS_CONFIG.to_dict()
        design["limit_v"] = self.stim_config.limit_v
        state = _Experiment(
            StimulusGenerator(StimulusConfig.from_dict(design)),
            copy.deepcopy(DEFAULT_PROTOCOL_CONFIG),
            copy.deepcopy(DEFAULT_FILTER_CONFIG),
        )
        self._reset_save_points(state)
        self._commit(
            state, Change.STIMULUS | Change.PROTOCOL | Change.FILTER | Change.RECORDING
        )

    @model_update
    def import_state(self, state: dict) -> None:
        """Stage every section first. A failed import leaves the old snapshot intact."""
        candidate = self._state
        changes = Change(0)
        if "stim_config" in state:
            design = StimulusConfig.from_dict(
                state["stim_config"] | {"limit_v": self.stim_config.limit_v}
            )
            if design != self.stim_config:
                candidate = replace(candidate, generator=self._generator(design))
                changes |= Change.STIMULUS

        # Explicit imports restore pending editor drafts even for an unchanged preset.
        if "protocol_config" in state:
            candidate = replace(
                candidate, protocol=ProtocolConfig(**state["protocol_config"])
            )
            changes |= Change.PROTOCOL
        if "filter_config" in state:
            candidate = replace(
                candidate, filters=FilterConfig(**state["filter_config"])
            )
            changes |= Change.FILTER

        if "experiment_config" in state or "experiment_metadata" in state:
            candidate = self._with_layout(
                candidate,
                state.get("experiment_metadata", candidate.metadata),
                state.get("experiment_config", candidate.config),
            )
            changes |= Change.LAYOUT

        self._commit(candidate, changes)

    def clear_experiment_data(self) -> None:
        self.update_recording(None, {}, {})

    def update_raw_data(self, df: pd.DataFrame) -> None:
        """Replace the recording with samples that have no accompanying metadata."""
        self.update_recording(df, {}, {})

    @model_update
    def update_recording(
        self,
        df: pd.DataFrame | None,
        metadata: dict,
        config: dict,
        *,
        from_file: bool = False,
    ) -> None:
        """Replace both frames, the recorded settings and the clock in one operation."""
        raw = _frame_snapshot(df)
        state = replace(self._state, raw=raw, filtered=raw, applied=None)
        state = self._with_layout(state, metadata, config)
        self._raw_unsaved = raw is not None and not from_file
        self._saved_analysis = self.analysis.snapshot(DEFAULT_FILTER_CONFIG)
        self._commit(state, Change.RECORDING)

    @model_update
    def restore_recording(
        self, raw: pd.DataFrame, document: RecordingDocument, *, metadata_only: bool = False
    ) -> None:
        """Compute from raw samples before publishing any loaded settings or plots."""
        mapping = document.recording.column_to_pin or {}
        if len(raw) != document.recording.total_samples:
            raise ValueError("Sample count does not match the loaded recording.")
        if not set(mapping).issubset(raw.columns):
            raise ValueError("The pin mapping refers to missing CSV columns.")
        settings = document.analysis
        filters = settings.filters
        # Resolve the incoming clock before applying filters. A clock change
        # invalidates results belonging to the previous recording only.
        state = replace(self._state, raw=_frame_snapshot(raw), filtered=raw, applied=None)
        state = self._with_layout(state, document.metadata, document.config)
        filtered = filter_recording(raw, filters, state.rate_hz)
        state = replace(state, filtered=filtered, filters=filters, applied=filters)
        self.analysis.restore(settings)
        if not metadata_only:
            self._raw_unsaved = False
        self._saved_analysis = settings
        self._saved_filters = filters
        self._commit(state, Change.RECORDING | Change.FILTER | Change.ANALYSIS)

    @staticmethod
    def _with_layout(state: _Experiment, metadata: dict, config: dict) -> _Experiment:
        """Invalidate clock-dependent samples when attaching a different clock."""
        if not isinstance(metadata, dict) or not isinstance(config, dict):
            raise TypeError("Recording metadata and configuration must be objects.")

        rate = None
        if state.raw is not None:
            try:
                rate = recording_sample_rate(state.raw, metadata.get("sample_rate_hz"))
            except (TypeError, ValueError):
                # Median correction and continuous preview also work without a clock.
                pass

        applied = state.applied
        previous = state.rate_hz
        same_rate = previous == rate or (
            previous is not None and rate is not None and isclose(previous, rate)
        )
        if not same_rate and applied and applied.requires_sample_rate:
            state = replace(state, filtered=state.raw, applied=None)

        return replace(
            state,
            rate_hz=rate,
            metadata=copy.deepcopy(metadata),
            config=copy.deepcopy(config),
        )

    @model_update
    def update_recording_metadata(self, metadata: dict, config: dict) -> None:
        """Attach metadata and notify consumers of the new layout once."""
        self._commit(self._with_layout(self._state, metadata, config), Change.LAYOUT)

    @model_update
    def mark_recording_saved(self, metadata: dict, *, metadata_only: bool = False) -> None:
        """A save can add file details, but cannot silently change the recording layout."""
        details = self._state.metadata | copy.deepcopy(metadata)

        # A standalone save may add the sample rate inferred from the CSV.
        layout_keys = (
            "stimulus_count",
            "samples_per_stimulus",
            "column_to_pin",
        )
        if any(
            details.get(key) != self._state.metadata.get(key) for key in layout_keys
        ) or (
            "sample_rate_hz" in metadata
            and metadata["sample_rate_hz"] != self.recording_rate_hz
        ):
            raise ValueError("Saving cannot change the recording layout.")

        # A JSON-only save cannot protect new samples. The sidecar contains
        # the recorded setup, which may differ from the current editors.
        if not metadata_only:
            self._raw_unsaved = False
        self._saved_analysis = self.recording_settings()
        if self.filter_config == self._saved_analysis.filters:
            self._saved_filters = self.filter_config
        if self._state.config.get("stim_config") == self.stim_config.to_dict():
            self.mark_design_saved()
        if self._state.config.get("protocol_config") == asdict(self._state.protocol):
            self._saved_protocol = self._state.protocol

        if details != self._state.metadata:
            self._commit(replace(self._state, metadata=details), Change.SAVE_DETAILS)

    @model_update
    def update_filtered_data(
        self, df: pd.DataFrame, *, applied_config: FilterConfig | None = None
    ) -> None:
        """Commit a completed filter job and its settings in the same snapshot."""
        state = self._state
        if state.raw is None:
            raise ValueError("Cannot apply filters without a recording.")

        raw = state.raw
        if (
            not raw.columns.equals(df.columns)
            or not raw.index.equals(df.index)
            or ("t_(s)" in raw and not raw["t_(s)"].equals(df["t_(s)"]))
        ):
            raise ValueError(
                "Filtered data must retain the recording channels and timeline."
            )

        changes = Change(0)
        if applied_config is not None and applied_config != state.filters:
            state = replace(state, filters=applied_config)
            changes |= Change.FILTER

        # Applying an identity filter still replaces the initial raw-data alias.
        if (
            applied_config != state.applied
            or state.filtered is None
            or state.filtered is state.raw
            or not state.filtered.equals(df)
        ):
            state = replace(state, filtered=_frame_snapshot(df), applied=applied_config)
            changes |= Change.SAMPLES

        self._commit(state, changes)

    @staticmethod
    def _generator(design: StimulusConfig) -> StimulusGenerator:
        """Reject designs that cannot produce a selectable step or a time axis."""
        if type(design.n_steps) is not int or design.n_steps < 1:
            raise ValueError("A stimulus requires at least one step.")
        if not isfinite(design.stim.dur_s) or design.stim.dur_s <= 0:
            raise ValueError("Stimulus duration must be positive and finite.")
        for pulse in design.stim.pulses:
            if not all(isfinite(value) for value in vars(pulse).values()):
                raise ValueError("Pulse parameters must be finite.")
        return StimulusGenerator(design)

    @model_update
    def set_stimulus_voltage_limit(self, limit_v: float) -> None:
        """Apply the preference to the design and the sampled waveform together."""
        if not 0 < limit_v <= NI_DAQ_MAX_OUTPUT_V:
            raise ValueError(
                f"Stimulus voltage limit must be above 0 and at most {NI_DAQ_MAX_OUTPUT_V:g} V."
            )
        if limit_v != self.stim_config.limit_v:
            self._set_design(self.stim_config, limit_v)

    @model_update
    def update_stim_config(self, stim_config: StimulusConfig) -> None:
        """Keep the saved voltage field subordinate to the active user preference."""
        self._set_design(stim_config, self.stim_config.limit_v)

    def _set_design(self, config: StimulusConfig, limit_v: float) -> None:
        design = StimulusConfig(
            dur_s=config.stim.dur_s,
            limit_v=limit_v,
            pulses=config.stim.pulses,
            n_steps=config.n_steps,
        )
        if self.stim_config != design:
            self._commit(
                replace(self._state, generator=self._generator(design)), Change.STIMULUS
            )

    @model_update
    def update_protocol_config(self, protocol_config: ProtocolConfig) -> None:
        if self._state.protocol != protocol_config:
            state = replace(self._state, protocol=copy.deepcopy(protocol_config))
            self._commit(state, Change.PROTOCOL)

    @model_update
    def update_filter_config(self, filter_config: FilterConfig) -> None:
        if self.filter_config != filter_config:
            self._commit(replace(self._state, filters=filter_config), Change.FILTER)

    def get_x_bounds(self):
        return (0, self.stim_config.stim.dur_s)

    def get_y_bounds(self):
        v_min, v_max = self.stim_generator.v_bounds()
        v_peak = max(abs(v_min), abs(v_max))
        return (-v_peak, v_peak)
