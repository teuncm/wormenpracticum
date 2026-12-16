"""Manage a stack of recording traces and pin labels."""

import pyqtgraph as pg

from app.feature.analysis.trace_clipping import TraceClipping
from app.shared.trace_rendering import RecordingTrace
from app.shared.view_helpers import active_plot_item


class RecordingTraceStack:
    """Keep the trace and label items for a stack of visible pins together."""

    def __init__(self, plot: pg.PlotWidget, clipping: TraceClipping):
        self._plot = plot
        self._clipping = clipping
        self.pins: tuple[int, ...] = ()
        self.curves: list[RecordingTrace] = []
        self.labels: list[pg.TextItem] = []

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
        self.curves.clear()
        self.labels.clear()
        self.pins = ()
