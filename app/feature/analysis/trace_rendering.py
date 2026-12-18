"""Manage a stack of recording traces and pin labels."""

from collections.abc import Sequence
from typing import Protocol

import numpy as np
import pyqtgraph as pg

from app.feature.analysis.display_selection import slice_stimulus_trace
from app.feature.analysis.trace_clipping import TraceClipping
from app.shared.trace_rendering import RecordingTrace
from app.shared.view_helpers import active_plot_item


class OverlaySource(Protocol):
    """Provide channels in display order, or None while samples are being prepared."""

    def samples_for(self, columns: tuple[str, ...]) -> tuple[np.ndarray, ...] | None: ...


class RecordingTraceStack:
    """Keep the trace and label items for a stack of visible pins together."""

    def __init__(self, plot: pg.PlotWidget, clipping: TraceClipping):
        self._plot = plot
        self._clipping = clipping
        self.pins: tuple[int, ...] = ()
        self.curves: list[RecordingTrace] = []
        self.labels: list[pg.TextItem] = []
        self.source: OverlaySource | None = None
        self.overlays: list[RecordingTrace] = []
        self._times: np.ndarray | None = None
        self._columns: tuple[str, ...] = ()
        self._slices: list[slice] = []
        self._rendered_source: OverlaySource | None = None

    def set_overlay_window(
        self, times: np.ndarray, columns: Sequence[str], slices: list[slice]
    ) -> None:
        """Use the foreground's exact timeline, including gaps and relative times."""
        columns = tuple(columns)
        changed = columns != self._columns or slices != self._slices
        self._times, self._columns, self._slices = times, columns, slices
        if changed or self.source is not self._rendered_source:
            self.refresh_overlays()

    def refresh_overlays(self) -> None:
        """Reuse the viewport-aware trace renderer without duplicating baselines."""
        source = self.source
        channels = (
            source.samples_for(self._columns)
            if source is not None and self._times is not None else None
        )
        if channels is None or self._times is None:
            # A full redraw may absorb the queued completion on a previously hidden tab.
            self._rendered_source = None
            for trace in self.overlays:
                self._plot.removeItem(trace)
            self.overlays.clear()
            return

        self._rendered_source = source
        while len(self.overlays) < len(self._columns):
            # The connected line, sample stems and dots all use this pen's color.
            color = pg.mkColor(pg.getConfigOption("foreground"))
            color.setAlphaF(0.28)
            trace = RecordingTrace(
                self._clipping.clip_samples, pen=pg.mkPen(color, width=1), show_baseline=False
            )
            trace.setZValue(-1)
            active_plot_item(self._plot).addItem(trace, ignoreBounds=True)
            self.overlays.append(trace)

        for samples, trace in zip(channels, self.overlays, strict=True):
            trace.set_samples(self._times, slice_stimulus_trace(samples, self._slices))
        self.position_overlays()

    def position_overlays(self) -> None:
        for trace, curve in zip(self.overlays, self.curves):
            if trace.pos() != curve.pos():
                trace.setPos(curve.pos().x(), curve.pos().y())

    def clear_overlay_window(self) -> None:
        self._times = None
        self._columns = ()
        self._slices = []
        self.refresh_overlays()

    def prepare(self, pins: tuple[int, ...], start_s: float) -> None:
        """Allocate items once per pin layout and reuse them for new samples."""
        if self.pins != pins:
            self.clear()
            self.pins = pins
            plot_item = active_plot_item(self._plot)
            for pin in pins:
                trace = RecordingTrace(self._clipping.clip_samples)
                self._plot.addItem(trace)
                self.curves.append(trace)
                label = pg.TextItem(str(pin), color=pg.getConfigOption("foreground"))
                # Anchor six pixels left of the trace, regardless of digit count or zoom.
                label.setAnchor((1 + 6 / label.boundingRect().width(), 0.5))
                plot_item.addItem(label, ignoreBounds=True)
                self.labels.append(label)

        for label in self.labels:
            if label.pos().x() != start_s:
                label.setPos(start_s, label.pos().y())

    def clear(self) -> None:
        """Remove the items and release their recording references."""
        for item in [*self.curves, *self.labels]:
            self._plot.removeItem(item)
        self.clear_overlay_window()
        self.curves.clear()
        self.labels.clear()
        self.pins = ()
