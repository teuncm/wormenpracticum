from dataclasses import replace

from app.app_model import AppModel
from app.feature.acquisition.protocol_config import PinRole
from app.feature.acquisition.protocol_view import ProtocolView


class ProtocolController:
    """Apply recording edits to the model and render the committed configuration."""

    def __init__(self, app_model: AppModel, protocol_view: ProtocolView):
        self.app_model = app_model
        self.protocol_view = protocol_view

        protocol_view.pin_role_requested.connect(self._change_pin_role)
        protocol_view.record_all_requested.connect(self._set_all_recording_pins)
        protocol_view.sample_rate_changed.connect(self._change_sample_rate)
        app_model.protocol_config_changed.connect(self.update_ui_from_model)
        app_model.stim_config_changed.connect(self._update_stimulus_preview)

        self.update_ui_from_model()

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
        self._update_stimulus_preview()

    def _update_stimulus_preview(self) -> None:
        generator = self.app_model.stim_generator
        self.protocol_view.stimulus_deck.set_sequence(
            generator,
            generator.config.limit_v,
            sample_rate_hz=self.protocol_view.actual_sample_rate_hz,
        )
