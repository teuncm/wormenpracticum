from html import escape
from math import isfinite

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget

from app.shared.view_helpers import active_plot_item


class TraceClipping(QObject):
    """Optionally keep each trace within its visible voltage band."""

    changed = Signal()

    def __init__(self, view: QWidget, plot: pg.PlotWidget):
        super().__init__(view)
        self._plot = active_plot_item(plot)
        self._title = ""
        self._box = plot.getViewBox()
        self._count = 1
        self._spacing = 0.0
        self._bounds: tuple[float, float] | None = None

        self.action = QAction("Clip traces (display only)", self)
        self.action.setCheckable(True)
        self.action.setToolTip("Peak detection and measurements use the full filtered signal.")
        self.action.toggled.connect(self._update_bounds)
        self.action.toggled.connect(self._update_plot_title)
        self._box.sigYRangeChanged.connect(self._update_bounds)

    def set_plot_title(self, title: str) -> None:
        """Set the trace title and retain the indicator across plot redraws."""
        self._title = title
        self._update_plot_title()

    def _update_plot_title(self) -> None:
        title = escape(self._title)
        clipping = self.action.isChecked()
        if clipping:
            title += ' <span style="font-size: 9pt;">· Display clipping on</span>'
        self._plot.setTitle(title)
        self._plot.titleLabel.setToolTip(self.action.toolTip() if clipping else "")

    def set_pin_layout(self, count: int, spacing: float) -> None:
        """Update the number of visible pin bands and the distance between baselines."""
        self._count = count
        self._spacing = spacing
        self._update_bounds()

    def _update_bounds(self, *_args) -> None:
        bounds = None
        if self.action.isChecked():
            lower, upper = self._box.viewRange()[1]
            if isfinite(lower) and isfinite(upper) and lower < upper:
                if self._count > 1:
                    # Each stacked trace has its own zero and must stay within its row.
                    half_span = min(self._spacing, (upper - lower) / self._count) / 2
                    lower, upper = -half_span, half_span
                bounds = (lower, upper)

        if bounds != self._bounds:
            self._bounds = bounds
            self.changed.emit()

    def clip_voltage(self, voltage: float) -> float:
        """Return the y coordinate for a measured voltage before the pin offset."""
        if self._bounds is None:
            return voltage
        lower, upper = self._bounds
        return min(max(voltage, lower), upper)

    def clip_samples(self, samples: np.ndarray) -> np.ndarray:
        """Clamp a display copy while keeping missing samples as gaps."""
        if self._bounds is None:
            return samples
        display = samples.astype(float, copy=True)
        np.clip(display, *self._bounds, out=display, where=np.isfinite(display))
        return display
