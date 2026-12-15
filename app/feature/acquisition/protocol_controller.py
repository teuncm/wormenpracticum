from dataclasses import replace

from PySide6.QtWidgets import QTabWidget

from app.app_model import AppModel, Change
from app.feature.acquisition.protocol_config import PinRole
from app.feature.acquisition.protocol_view import ProtocolView
from app.shared.deferred_tab_draw import DeferredTabDraw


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

        peak_v = generator.sampled_peak_v(rate) if rate is not None else 0.0
        self.protocol_view.set_sampled_stimulus_range(
            generator.config.stim.dur_s, peak_v or generator.config.limit_v, rate
        )

        if not generator.stims:
            self.protocol_view.clear_sampled_stimuli("no stimuli configured")
        elif rate is None:
            self.protocol_view.clear_sampled_stimuli("select a recording pin")
        else:
            self.protocol_view.show_sampled_stimuli(
                generator.iter_sampled_steps(rate), rate
            )
