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
        self._pin_labels: tuple[str, ...] = ()
        self.curves: list[RecordingTrace] = []
        self.labels: list[pg.TextItem] = []

    def prepare(
        self, pin_labels: tuple[str, ...], start_s: float, *, reuse: bool
    ) -> None:
        """Allocate items once per pin layout and keep them on filter refreshes."""
        if not reuse or self._pin_labels != pin_labels:
            self.clear()
            self._pin_labels = pin_labels
            plot_item = active_plot_item(self._plot)
            for pin in pin_labels:
                trace = RecordingTrace(self._clipping.clip_samples)
                self._plot.addItem(trace)
                self.curves.append(trace)
                label = pg.TextItem(
                    pin, color=pg.getConfigOption("foreground"), anchor=(1, 0.5)
                )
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
        self._pin_labels = ()
