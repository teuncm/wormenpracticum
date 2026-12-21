from PySide6.QtCore import Signal

from app.feature.nidaq.capture_plan import DeviceLimits
from app.feature.nidaq.nidaq_constants import NI_DAQ_CHECKING_STATUS
from app.shared.model_updates import Model, model_update


class NidaqModel(Model):
    """Publish discovery results as one coherent identity and set of limits."""

    discovery_state_changed = Signal()

    def __init__(self):
        super().__init__()

        self._device: tuple[str | None, str, DeviceLimits | None] = (
            None,
            NI_DAQ_CHECKING_STATUS,
            None,
        )

    @property
    def device_name(self) -> str | None:
        return self._device[0]

    @property
    def device_status(self) -> str:
        return self._device[1]

    @property
    def limits(self) -> DeviceLimits | None:
        return self._device[2]

    @model_update
    def set_discovery_state(
        self, device_name: str | None, status: str, limits: DeviceLimits | None = None
    ) -> None:
        """Publish the complete device state only when a poll detects a change."""
        if (device_name, status, limits) == self._device:
            return

        self._device = (device_name, status, limits)

        self.discovery_state_changed.emit()
