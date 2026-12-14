"""Shared viewport and rendering controls for recorded voltage traces."""

from collections.abc import Sequence

import pandas as pd
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QWidget

from app.feature.analysis.trace_clipping import TraceClipping
from app.feature.analysis.trace_rendering import RecordingTraceStack
from app.feature.analysis.vertical_scale import (
    apply_vertical_range,
    create_analysis_trace_plot,
    position_stacked_traces,
    set_sample_zoom_limit,
    vertical_pin_layout,
)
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
        self._stacked = stacked
        self._scaling = False
        if not stacked:
            trace = RecordingTrace(self.clipping.clip_samples)
            self.plot.addItem(trace)
            self.stack.curves.append(trace)
        self.clipping.changed.connect(self._refresh_trace_clipping)
        self.zoom.zoomChanged.connect(self.update_vertical_scale)

    def configure_recording(
        self,
        data: pd.DataFrame | None,
        metadata: dict,
        channels: Sequence[str],
        *,
        refit_amplitude: bool,
        preserve_range: bool,
    ) -> None:
        """Fit display scales for a new recording and keep them on filter refreshes."""
        if refit_amplitude:
            set_sample_zoom_limit(self.plot, data, metadata)
            if not preserve_range and data is not None and channels:
                count = len(channels) if self._stacked else 1
                self.zoom.fit_amplitude(data, channels, count)

    def fit_timeline(
        self, first_time: float, last_time: float, *, preserve_x: bool = False
    ) -> None:
        """Fit a stacked timeline and keep some space for the pin labels."""
        if preserve_x and self.view_box.mouseEnabled()[0]:
            return
        duration = max(last_time - first_time, 1e-6)
        self.view_box.fit_x(first_time - duration * 0.1, last_time, padding=0.02)

    def update_vertical_scale(self, *_args, fit_axis: bool = True) -> None:
        """Move pin baselines and resize the voltage range without remeasuring data."""
        count = len(self.stack.curves)
        if not count:
            self.offsets = []
            return
        amplitude = self.zoom.visible_amplitude
        self.spacing, self.offsets = vertical_pin_layout(amplitude, count)
        if self._stacked:
            position_stacked_traces(self.stack.curves, self.stack.labels, self.offsets)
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
        for trace in self.stack.curves:
            trace.update_clipping()
        if not self._scaling:
            self.clipping_changed.emit()
