from dataclasses import replace

from PySide6.QtWidgets import QTabWidget

from app.app_model import AppModel, Change
from app.feature.acquisition.protocol_config import PinRole
from app.feature.acquisition.protocol_view import ProtocolView
from app.feature.nidaq.capture_plan import CapturePlan
from app.feature.stimulus.stimulus_config import StimulusConfig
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
        self._preview_key: tuple[StimulusConfig, float | None] | None = None

        page = protocol_view.parentWidget() if tabs is not None else None
        self._preview_draw = DeferredTabDraw(self._draw_stimulus_preview, page, tabs)

        protocol_view.pin_role_requested.connect(self._change_pin_role)
        protocol_view.record_all_requested.connect(self._set_all_recording_pins)
        protocol_view.sample_rate_changed.connect(self._change_sample_rate)
        app_model.state_changed.connect(self._model_changed)

        self.update_ui_from_model()

    def _model_changed(self, changes: Change) -> None:
        """A combined import needs only one preview, at the committed clock rate."""
        if changes & Change.PROTOCOL:
            self.update_ui_from_model()
        elif changes & Change.STIMULUS:
            self._preview_draw.request()

    def _change_pin_role(self, pin: int, role: int) -> None:
        config = self.app_model.protocol_config.with_pin_role(pin, PinRole(role))
        self.app_model.update_protocol_config(config)

    def _set_all_recording_pins(self, enabled: bool) -> None:
        self.app_model.update_protocol_config(
            self.app_model.protocol_config.with_all_recording_pins(enabled)
        )

    def _change_sample_rate(self) -> None:
        self.app_model.update_protocol_config(
            replace(
                self.app_model.protocol_config,
                sample_rate_divider=self.protocol_view.sample_rate_divider,
            )
        )

    def update_ui_from_model(self) -> None:
        self.protocol_view.update_from_config(self.app_model.protocol_config)
        self._preview_draw.request()

    def _draw_stimulus_preview(self) -> None:
        generator = self.app_model.stim_generator
        rate = self.app_model.protocol_config.sample_rate_hz

        # Pin roles can change without altering either the command or its clock.
        key = (generator.config, rate)
        if key == self._preview_key:
            return

        duration = generator.config.stim.dur_s
        limit = generator.config.limit_v
        plan = CapturePlan.from_config(self.app_model.protocol_config, generator)
        # A single sample is still useful to preview even though finite output
        # requires two. Only skip sampling when the allocation itself is unsafe.
        if rate is None or not generator.stims or plan.capacity_error():
            self.protocol_view.set_sampled_stimulus_range(duration, limit, rate)
            reason = "select a recording pin" if rate is None else "buffer too large"
            self.protocol_view.clear_sampled_stimuli(
                reason if generator.stims else "no stimuli configured"
            )
        else:
            sequence = SampledStimulusSequence.from_waveforms(
                generator.iter_sampled_steps(rate), rate, duration
            )
            self.protocol_view.set_sampled_stimulus_range(
                sequence.duration_s, sequence.peak_v or limit, sequence.rate_hz
            )
            self.protocol_view.show_sampled_stimuli(sequence.steps, sequence.rate_hz)

        self._preview_key = key
