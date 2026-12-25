"""Shared viewport and rendering controls for recorded voltage traces."""

from collections.abc import Sequence

import pandas as pd
from PySide6.QtCore import QObject, QPointF, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QSplitter, QWidget

from app.feature.analysis.hover_cursor import (
    CursorPoint,
    HoverCursor,
    format_cursor_value,
)
from app.feature.analysis.trace_clipping import TraceClipping
from app.feature.analysis.trace_rendering import RecordingTraceStack
from app.feature.analysis.vertical_scale import (
    apply_vertical_range,
    create_analysis_trace_plot,
    position_stacked_traces,
    set_sample_zoom_limit,
    vertical_pin_layout,
)
from app.shared.constants import PLOT_GRID_ALPHA_DEFAULT, PLOT_HORIZONTAL_PADDING
from app.shared.plot_navigation import HorizontalViewBox
from app.shared.trace_rendering import RecordingTrace


class AnalysisTracePanel(QObject):
    """Own trace navigation and display geometry independently of measurement overlays."""

    scale_changed = Signal()
    clipping_changed = Signal()

    def __init__(self, owner: QWidget, *, stacked: bool = True, x_label: str = "Time"):
        super().__init__(owner)
        self.view_box = HorizontalViewBox()
        self.frame, self.plot, self.zoom = create_analysis_trace_plot(
            x_label=x_label, view_box=self.view_box
        )
        self.clipping = TraceClipping(owner, self.plot)
        self.stack = RecordingTraceStack(self.plot, self.clipping)
        self.offsets: list[float] = []
        self.spacing = 0.0
        self.scale_v: float | None = None
        self._stacked = stacked
        self._scaling = False
        if not stacked:
            trace = RecordingTrace(self.clipping.clip_samples)
            self.plot.addItem(trace)
            self.stack.curves.append(trace)
        self.clipping.changed.connect(self._refresh_trace_clipping)
        self.zoom.zoomChanged.connect(self.update_vertical_scale)

        self.pin_label = ""
        self.show_cursor = QAction(
            "Show hover cursor", self, checkable=True, checked=True
        )
        self.show_grid = QAction("Show grid", self, checkable=True)
        self.show_unsmoothed = QAction("Show unsmoothed signal", self, checkable=True)
        self.cursor = HoverCursor(self.plot, self._nearest_sample)
        self.show_cursor.toggled.connect(self.cursor.set_enabled)
        self.scale_changed.connect(self.cursor.hide)
        self.clipping_changed.connect(self.cursor.hide)

        # Only the time traces follow the View menu. Result plots keep their grid.
        self.show_grid.toggled.connect(self._set_grid)
        self._set_grid(self.show_grid.isChecked())

    def split_with(self, result: QWidget, name: str) -> QSplitter:
        """Give the trace and its analysis result equal space by default."""
        plots = QSplitter(Qt.Orientation.Vertical)
        plots.setObjectName(name)
        plots.setChildrenCollapsible(False)
        plots.addWidget(self.frame)
        plots.addWidget(result)
        plots.setSizes([280, 280])
        return plots

    def _set_grid(self, enabled: bool) -> None:
        self.plot.showGrid(x=enabled, y=enabled, alpha=PLOT_GRID_ALPHA_DEFAULT)

    def _nearest_sample(self, position: QPointF) -> CursorPoint | None:
        """Snap to a pin's baseline first, then to its nearest recorded sample."""
        if not self.stack.curves or not self.offsets:
            return None
        # Pin rows are equally spaced even when the selection skips physical pins.
        rank = max(0, min(len(self.offsets) - 1, round(position.y() / self.spacing)))
        sample = self.stack.curves[rank].nearest_sample(position.x())
        if sample is None:
            return None

        time_s, voltage = sample
        pin = f"Pin {self.stack.pins[rank]}" if self._stacked else self.pin_label
        # Clip only the marker. The readout always reports the filtered voltage.
        height = self.offsets[rank] + self.clipping.clip_voltage(voltage)
        time_text = format_cursor_value(time_s, "s")
        voltage_text = format_cursor_value(voltage, "V")
        return CursorPoint(time_s, height, f"{pin}\n{time_text} · {voltage_text}")

    def configure_recording(
        self,
        data: pd.DataFrame | None,
        sample_rate_hz: float | None,
        channels: Sequence[str],
        *,
        refit_amplitude: bool,
        preserve_range: bool,
    ) -> None:
        """Fit display scales for a new recording and keep them on filter refreshes."""
        self.cursor.hide()
        if refit_amplitude:
            set_sample_zoom_limit(self.plot, data, sample_rate_hz)
            if self.scale_v is None and not preserve_range and data is not None and channels:
                count = len(channels) if self._stacked else 1
                self.zoom.fit_amplitude(data, channels, count)

    def fit_timeline(
        self, first_time: float, last_time: float, *, preserve_x: bool = False
    ) -> None:
        """Leave space after the last sample and reserve the left margin for pin numbers."""
        if preserve_x and self.view_box.mouseEnabled()[0]:
            return
        duration = max(last_time - first_time, 1e-6)
        label_margin = duration * 0.08 if self._stacked else 0
        self.view_box.fit_x(
            first_time - label_margin, last_time + duration * PLOT_HORIZONTAL_PADDING
        )

    def update_vertical_scale(self, *_args, fit_axis: bool = True) -> None:
        """Move pin baselines and resize the voltage range without remeasuring data."""
        count = len(self.stack.curves)
        if not count:
            self.offsets = []
            return
        amplitude = (
            self.zoom.visible_amplitude
            if self.scale_v is None
            else 2 * self.scale_v * count / self.zoom.factor
        )
        self.spacing, self.offsets = vertical_pin_layout(amplitude, count)
        if self._stacked:
            position_stacked_traces(self.stack.curves, self.stack.labels, self.offsets)
            self.stack.position_overlays()
        self.clipping.set_pin_layout(count, self.spacing)
        # A Y-range change also updates clipping. Move markers only once, after
        # both the baselines and the final clipping bounds have settled.
        self._scaling = True
        try:
            if fit_axis:
                apply_vertical_range(self.plot, amplitude, count)
            self.clipping.update_bounds()
        finally:
            self._scaling = False
        self.scale_changed.emit()

    def _refresh_trace_clipping(self) -> None:
        for trace in (*self.stack.curves, *self.stack.overlays):
            trace.update_clipping()
        if not self._scaling:
            self.clipping_changed.emit()
