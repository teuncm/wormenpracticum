"""Lazy, shared preparation of analysis overlays on the recording worker."""

import logging
from concurrent.futures import Future

import numpy as np
import pandas as pd
from PySide6.QtCore import QObject, Qt, Signal

from app.feature.filter.filter_config import FilterConfig
from app.feature.filter.filters import filter_recording, filter_worker

logger = logging.getLogger(__name__)


class UnsmoothedRecording(QObject):
    """Cache corrected channels for one recording and one correction configuration."""

    ready = Signal(object)
    _finished = Signal()

    def __init__(
        self, raw: pd.DataFrame, config: FilterConfig, rate: float | None, parent: QObject
    ):
        super().__init__(parent)
        self.config = config
        self._raw = raw
        self._rate = rate
        self._channels: dict[str, np.ndarray] = {}
        self._running: Future[pd.DataFrame] | None = None
        self._finished.connect(self._publish, Qt.ConnectionType.QueuedConnection)

    def samples_for(self, columns: tuple[str, ...]) -> tuple[np.ndarray, ...] | None:
        """Return cached channels in order and batch any missing pins on the worker."""
        if not (
            self.config.requires_sample_rate
            or self.config.invert_polarity
            or self.config.remove_dc_offset
        ):
            # With smoothing alone the overlay is a read-only view of the raw samples.
            return tuple(self._raw[name].to_numpy() for name in columns)

        missing = [name for name in columns if name not in self._channels]
        if not missing:
            return tuple(self._channels[name] for name in columns)

        if self._running is None:
            # Correct whole channels so changing the visible interval cannot shift the median.
            frame = self._raw[["t_(s)", *missing]]
            self._running = filter_worker.submit(filter_recording, frame, self.config, self._rate)
            self._running.add_done_callback(self._notify)
        return None

    def discard(self) -> None:
        """Ignore a late result when the recording or correction settings change."""
        if self._running is not None:
            self._running.cancel()
            self._running = None
        self._channels.clear()
        self._raw = pd.DataFrame()
        self.deleteLater()

    def _notify(self, _future: Future) -> None:
        try:
            self._finished.emit()
        except RuntimeError:
            # The cache may have been discarded while the worker was running.
            pass

    def _publish(self) -> None:
        future, self._running = self._running, None
        if future is None:
            return
        try:
            result = future.result()
        except (TypeError, ValueError, RuntimeError):
            logger.exception("Could not prepare unsmoothed traces")
            return

        for name in result:
            if name != "t_(s)":
                self._channels[name] = result[name].to_numpy()
        self.ready.emit(self)
