import copy
import dataclasses
from math import isclose

import pandas as pd
from PySide6.QtCore import QObject, Signal

from app.feature.acquisition.protocol_config import ProtocolConfig
from app.feature.filter.filter_config import FilterConfig
from app.feature.nidaq.nidaq_constants import NI_DAQ_MAX_OUTPUT_V
from app.feature.stimulus.stimulus_config import StimulusConfig
from app.feature.stimulus.stimulus_generator import StimulusGenerator
from app.shared.constants import (
    DEFAULT_FILTER_CONFIG,
    DEFAULT_LIMIT_V,
    DEFAULT_PROTOCOL_CONFIG,
    DEFAULT_STIMULUS_CONFIG,
)
from app.shared.recording_metadata import recording_sample_rate


class AppModel(QObject):
    """Own the experiment configuration, recording, and derived data."""

    # Current design and recorded state.
    stim_config: StimulusConfig
    protocol_config: ProtocolConfig
    filter_config: FilterConfig
    experiment_config: dict
    experiment_metadata: dict
    raw_data_df: pd.DataFrame | None

    # Derived waveform and filtered samples used by the views.
    stim_generator: StimulusGenerator
    # The filtered frame initially points to the raw recording until a filter is applied.
    filtered_data_df: pd.DataFrame | None

    stim_config_changed = Signal()
    protocol_config_changed = Signal()
    filter_config_changed = Signal()

    recording_changed = Signal()
    recording_layout_changed = Signal()
    filtered_data_changed = Signal()
    recording_metadata_changed = Signal(object)

    def __init__(self):
        super().__init__()

        self.stim_config = copy.deepcopy(DEFAULT_STIMULUS_CONFIG)
        self._stimulus_voltage_limit_v = DEFAULT_LIMIT_V
        self.protocol_config = copy.deepcopy(DEFAULT_PROTOCOL_CONFIG)
        self.filter_config = copy.deepcopy(DEFAULT_FILTER_CONFIG)

        self.experiment_config = {}
        self.experiment_metadata = {}
        self.raw_data_df = None
        self.recording_rate_hz: float | None = None

        self.stim_generator = StimulusGenerator(self.stim_config)
        self.filtered_data_df = None
        self.applied_filter_config: FilterConfig | None = None

    def export_state(self):
        """Export editable experiment settings for saving or resetting."""
        return {
            "stim_config": self.stim_config.to_dict(),
            "protocol_config": dataclasses.asdict(self.protocol_config),
            "filter_config": dataclasses.asdict(self.filter_config),
        }

    def import_state(self, state: dict):
        """Decode the entire import before publishing any part of it to Qt."""
        protocol = (
            ProtocolConfig(**state["protocol_config"])
            if "protocol_config" in state
            else None
        )
        filters = (
            FilterConfig(**state["filter_config"]) if "filter_config" in state else None
        )
        generator = None
        if "stim_config" in state:
            design = StimulusConfig.from_dict(
                state["stim_config"] | {"limit_v": self._stimulus_voltage_limit_v}
            )
            if design != self.stim_config:
                generator = StimulusGenerator(design)

        layout_changed = "experiment_config" in state or "experiment_metadata" in state
        if layout_changed:
            self._set_recording_layout(
                state.get("experiment_metadata", self.experiment_metadata),
                state.get("experiment_config", self.experiment_config),
            )

        if generator is not None:
            self.stim_config = generator.config
            self.stim_generator = generator
        if protocol is not None:
            self.protocol_config = protocol
        if filters is not None:
            self.filter_config = filters

        # A reset also restores any uncommitted editor values in the imported sections.
        if generator is not None:
            self.stim_config_changed.emit()
        if protocol is not None:
            self.protocol_config_changed.emit()
        if filters is not None:
            self.filter_config_changed.emit()
        if layout_changed:
            self.recording_layout_changed.emit()

    def clear_experiment_data(self):
        """Clear samples and recorded settings as one change."""
        self.update_recording(None, {}, {})

    def update_raw_data(self, df: pd.DataFrame):
        """Replace the recording with samples that have no accompanying metadata."""
        if self.raw_data_df is not df:
            self.update_recording(df, {}, {})

    def update_recording(self, df: pd.DataFrame | None, metadata: dict, config: dict):
        """Replace a recording and its settings together before notifying views."""
        self.raw_data_df = df
        self.filtered_data_df = df
        self.applied_filter_config = None
        self._set_recording_layout(metadata, config)
        self.recording_changed.emit()

    def _set_recording_layout(self, metadata: dict, config: dict) -> None:
        """Invalidate clock-dependent samples when attaching a different clock."""
        rate = None
        if self.raw_data_df is not None:
            try:
                rate = recording_sample_rate(
                    self.raw_data_df, metadata.get("sample_rate_hz")
                )
            except (TypeError, ValueError):
                # Median correction and continuous preview also work without a clock.
                pass

        applied = self.applied_filter_config
        previous = self.recording_rate_hz
        same_rate = previous == rate or (
            previous is not None and rate is not None and isclose(previous, rate)
        )
        if (
            not same_rate
            and applied
            and (applied.smoothing_method is not None or applied.suppress_50hz)
        ):
            self.filtered_data_df = self.raw_data_df
            self.applied_filter_config = None

        self.recording_rate_hz = rate
        self.experiment_metadata = copy.deepcopy(metadata)
        self.experiment_config = copy.deepcopy(config)

    def update_recording_metadata(self, metadata: dict, config: dict):
        """Attach metadata and notify consumers of the new layout once."""
        self._set_recording_layout(metadata, config)
        self.recording_layout_changed.emit()

    def mark_recording_saved(self, metadata: dict) -> None:
        """Publish save details without resetting analysis, filtering or zoom."""
        self.experiment_metadata = copy.deepcopy(metadata)
        self.recording_metadata_changed.emit(self.experiment_metadata)

    def update_filtered_data(
        self,
        df: pd.DataFrame,
        *,
        applied_config: FilterConfig | None = None,
        commit_settings: bool = True,
    ):
        """Publish the samples and the settings used to produce them together."""
        # Applying an identity filter still replaces the initial raw-data alias.
        if (
            applied_config == self.applied_filter_config
            and self.filtered_data_df is not None
            and self.filtered_data_df is not self.raw_data_df
            and self.filtered_data_df.equals(df)
        ):
            if commit_settings and applied_config is not None:
                self.update_filter_config(applied_config)
            return

        self.filtered_data_df = df
        self.applied_filter_config = applied_config
        if commit_settings and applied_config is not None:
            self.update_filter_config(applied_config)
        self.filtered_data_changed.emit()

    def set_stimulus_voltage_limit(self, limit_v: float) -> None:
        """Apply the user limit to the current design and subsequent stimulus edits."""
        if not 0 < limit_v <= NI_DAQ_MAX_OUTPUT_V:
            raise ValueError(
                f"Stimulus voltage limit must be above 0 and at most {NI_DAQ_MAX_OUTPUT_V:g} V."
            )
        if limit_v != self._stimulus_voltage_limit_v:
            self._stimulus_voltage_limit_v = limit_v
            self.update_stim_config(self.stim_config)

    def update_stim_config(self, stim_config: StimulusConfig):
        """Update the editable stimulus design using the current output limit."""
        # Keep the legacy limit field when saving, but take the active limit from Preferences.
        stim_config = StimulusConfig(
            dur_s=stim_config.stim.dur_s,
            limit_v=self._stimulus_voltage_limit_v,
            pulses=stim_config.stim.pulses,
            n_steps=stim_config.n_steps,
        )
        if self.stim_config == stim_config:
            return

        stim_generator = StimulusGenerator(stim_config)
        self.stim_config = stim_config
        self.stim_generator = stim_generator
        self.stim_config_changed.emit()

    def update_protocol_config(self, protocol_config: ProtocolConfig):
        """Update the protocol config with a new config object."""
        if self.protocol_config == protocol_config:
            return

        self.protocol_config = protocol_config
        self.protocol_config_changed.emit()

    def update_filter_config(self, filter_config: FilterConfig):
        """Update the filter config with a new config object."""
        if self.filter_config == filter_config:
            return

        self.filter_config = filter_config
        self.filter_config_changed.emit()

    def get_x_bounds(self):
        t_max = self.stim_generator.config.stim.dur_s

        return (0, t_max)

    def get_y_bounds(self):
        v_min, v_max = self.stim_generator.v_bounds()
        v_peak = max(abs(v_min), abs(v_max))

        return (-v_peak, v_peak)
