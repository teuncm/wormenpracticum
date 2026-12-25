from dataclasses import replace

from PySide6.QtWidgets import QTabWidget

from app.app_model import AppModel, Change
from app.feature.acquisition.protocol_config import PinRole
from app.feature.acquisition.protocol_view import ProtocolView
from app.feature.nidaq.capture_plan import CapturePlan
from app.feature.nidaq.nidaq_constants import NI_DAQ_STIMULATION_RATE_HZ
from app.shared.deferred_tab_draw import DeferredTabDraw
from app.shared.sampled_sequence import SampledStimulusSequence


class ProtocolController:
    """Apply recording edits to the model and render the committed configuration."""

    def __init__(
        self,
        app_model: AppModel,
        protocol_view: ProtocolView,
        *,
        tabs: QTabWidget | None = None,
    ):
        self.app_model = app_model
        self.protocol_view = protocol_view

        self._preview_draw = None
        if protocol_view.stimulus_preview_enabled:
            page = protocol_view.parentWidget() if tabs is not None else None
            self._preview_draw = DeferredTabDraw(self._draw_stimulus_preview, page, tabs)

        protocol_view.stimulation_requested.connect(self._change_stimulation)
        protocol_view.hold_negative_at_zero.toggled.connect(self._hold_negative_at_zero)
        protocol_view.recording_requested.connect(self._change_recording)
        protocol_view.record_all_requested.connect(self._set_all_recording_pins)
        protocol_view.record_by_stimulation_requested.connect(self._select_by_stimulation)
        protocol_view.sample_rate_changed.connect(self._change_sample_rate)
        app_model.state_changed.connect(self._model_changed)

        self.update_ui_from_model()
        if self._preview_draw is not None:
            self._preview_draw.request()

    def _model_changed(self, changes: Change) -> None:
        """The output preview depends on the design alone."""
        if changes & Change.PROTOCOL:
            self.update_ui_from_model()
        if self._preview_draw is not None and changes & Change.STIMULUS:
            self._preview_draw.request()

    def _change_stimulation(self, pin: int, role: int) -> None:
        config = self.app_model.protocol_config.with_stimulation_role(pin, PinRole(role))
        self.app_model.update_protocol_config(config)

    def _hold_negative_at_zero(self, enabled: bool) -> None:
        """Retain the selected hardware route when the inverted waveform is disabled."""
        config = replace(self.app_model.protocol_config, hold_negative_at_zero=enabled)
        self.app_model.update_protocol_config(config)

    def _change_recording(self, pin: int, enabled: bool) -> None:
        config = self.app_model.protocol_config.with_recording_pin(pin, enabled)
        self.app_model.update_protocol_config(config)

    def _set_all_recording_pins(self, enabled: bool) -> None:
        self.app_model.update_protocol_config(
            self.app_model.protocol_config.with_all_recording_pins(enabled)
        )

    def _select_by_stimulation(self, stimulated: bool) -> None:
        config = self.app_model.protocol_config.with_recording_pins_by_stimulation(
            stimulated=stimulated
        )
        self.app_model.update_protocol_config(config)

    def _change_sample_rate(self) -> None:
        self.app_model.update_protocol_config(
            replace(
                self.app_model.protocol_config,
                sample_rate_divider=self.protocol_view.sample_rate_divider,
            )
        )

    def update_ui_from_model(self) -> None:
        self.protocol_view.update_from_config(self.app_model.protocol_config)

    def _draw_stimulus_preview(self) -> None:
        generator = self.app_model.stim_generator
        rate = NI_DAQ_STIMULATION_RATE_HZ

        duration = generator.config.stim.dur_s
        limit = generator.config.limit_v
        plan = CapturePlan.from_config(self.app_model.protocol_config, generator)

        # Keep the output preview available even with no recording pins.
        if not generator.stims or plan.capacity_error(output_only=True):
            self.protocol_view.set_sampled_stimulus_range(duration, limit, rate)
            self.protocol_view.clear_sampled_stimuli(
                "buffer too large" if generator.stims else "no stimuli configured"
            )
        else:
            sequence = SampledStimulusSequence.from_waveforms(
                generator.iter_sampled_steps(rate), rate, duration
            )
            self.protocol_view.set_sampled_stimulus_range(
                sequence.duration_s, sequence.peak_v or limit, sequence.rate_hz
            )
            self.protocol_view.show_sampled_stimuli(sequence.steps, sequence.rate_hz)
