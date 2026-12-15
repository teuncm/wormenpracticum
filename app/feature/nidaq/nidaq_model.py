from PySide6.QtCore import Signal

from app.feature.nidaq.nidaq_constants import NI_DAQ_UNAVAILABLE_STATUS
from app.shared.model_updates import Model, model_update


class NidaqModel(Model):
    """Publish discovery results as a single name and status pair."""

    discovery_state_changed = Signal()

    def __init__(self):
        super().__init__()

        self._device: tuple[str | None, str] = (None, NI_DAQ_UNAVAILABLE_STATUS)

    @property
    def device_name(self) -> str | None:
        return self._device[0]

    @property
    def device_status(self) -> str:
        return self._device[1]

    @model_update
    def set_discovery_state(self, device_name: str | None, status: str) -> None:
        """Publish the complete device state only when a poll detects a change."""
        if (device_name, status) == (self.device_name, self.device_status):
            return

        self._device = (device_name, status)

        self.discovery_state_changed.emit()
