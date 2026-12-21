"""Read NI-DAQmx capabilities without reserving or resetting the device."""

from math import isfinite
from threading import Thread
from time import monotonic

from nidaqmx.errors import Error as NidaqError
from nidaqmx.system import System
from PySide6.QtCore import QObject, Qt, QTimer, Signal

from app.feature.acquisition.protocol_mapping import LOGICAL_CHANNEL_COUNT
from app.feature.nidaq.capture_plan import DeviceLimits
from app.feature.nidaq.nidaq_constants import (
    NI_DAQ_DISCOVERY_POLL_INTERVAL_MS,
    NI_DAQ_DISCOVERY_TIMEOUT_MS,
    NI_DAQ_MAX_OUTPUT_V,
    NI_DAQ_UNAVAILABLE_STATUS,
)
from app.feature.nidaq.nidaq_model import NidaqModel


def _error_summary(error: Exception) -> str:
    """Keep long DAQmx diagnostics from expanding the recording controls."""
    lines = str(error).strip().splitlines()
    return lines[0][:140] if lines else type(error).__name__


def discover_device() -> tuple[str | None, str, DeviceLimits | None]:
    """Check physical devices for the channels used by the recording tasks."""
    status = NI_DAQ_UNAVAILABLE_STATUS
    try:
        devices = list(System.local().devices)
    except (NidaqError, OSError) as exc:
        return None, f"NI-DAQ driver unavailable: {_error_summary(exc)}", None

    for device in devices:
        try:
            if device.is_simulated:
                continue

            # DAQmx can retain a disconnected device name. A live capability
            # query also catches inactive devices before reporting readiness.
            ports = {port.name.split("/")[-1] for port in device.do_ports}
            if (
                len(device.ai_physical_chans) < LOGICAL_CHANNEL_COUNT
                or len(device.ao_physical_chans) < 2
                or not {"port0", "port2"} <= ports
            ):
                status = f"NI-DAQ incompatible: {device.name} lacks required channels"
                continue

            ranges = device.ao_voltage_rngs
            if not any(
                low <= -NI_DAQ_MAX_OUTPUT_V and high >= NI_DAQ_MAX_OUTPUT_V
                for low, high in zip(ranges[::2], ranges[1::2])
            ):
                status = f"NI-DAQ incompatible: {device.name} needs ±{NI_DAQ_MAX_OUTPUT_V:g} V output"
                continue

            limits = DeviceLimits(
                device.ai_max_single_chan_rate,
                device.ai_max_multi_chan_rate,
                device.ai_min_rate,
                device.ao_max_rate,
                device.ao_min_rate,
            )
            if not all(
                isfinite(rate) and rate > 0
                for rate in (limits.ai_single, limits.ai_aggregate, limits.ao_max)
            ):
                status = f"NI-DAQ incompatible: {device.name} lacks buffered I/O"
                continue

            return device.name, f"{device.product_type} ({device.name})", limits
        except (NidaqError, OSError) as exc:
            if getattr(exc, "error_code", None) == -88705:
                status = f"NI-DAQ disconnected: {device.name}"
            else:
                status = f"NI-DAQ error: {_error_summary(exc)}"

    return None, status, None


class DevicePoller(QObject):
    """Run at most one read-only driver query and publish results on the Qt thread."""

    _finished = Signal(object, str, object)

    def __init__(self, model: NidaqModel, parent: QObject):
        super().__init__(parent)
        self._model = model
        self._started: float | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(NI_DAQ_DISCOVERY_POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._poll)
        self._finished.connect(self._publish, Qt.ConnectionType.QueuedConnection)

    def start(self) -> None:
        self._timer.start()
        self._poll()

    def stop(self) -> None:
        self._timer.stop()

    def _poll(self) -> None:
        if self._started is not None:
            if (monotonic() - self._started) * 1000 >= NI_DAQ_DISCOVERY_TIMEOUT_MS:
                self._model.set_discovery_state(
                    None, "NI-DAQ not responding. Check USB and power."
                )
            return

        self._started = monotonic()
        # A disconnected USB driver can block indefinitely. Never queue more
        # probes behind it or require the application to wait for it on exit.
        Thread(target=self._probe, name="nidaq-discovery", daemon=True).start()

    def _probe(self) -> None:
        result = discover_device()
        try:
            self._finished.emit(*result)
        except RuntimeError:
            # The main window was closed during discovery.
            pass

    def _publish(
        self, name: str | None, status: str, limits: DeviceLimits | None
    ) -> None:
        self._started = None
        if self._timer.isActive():
            self._model.set_discovery_state(name, status, limits)
