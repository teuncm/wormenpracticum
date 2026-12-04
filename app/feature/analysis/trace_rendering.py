"""Reduce dense recording traces for display without moving their extrema."""

from bisect import bisect_left, bisect_right

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt

from app.feature.analysis.trace_clipping import TraceClipping
from app.shared.view_helpers import active_plot_item

MIN_SAMPLE_SPACING_PX = 8


def trace_render_indices(samples: np.ndarray, block_size: int) -> np.ndarray:
    """Keep ordered endpoints and extrema, and keep every point around gaps."""
    complete = samples.size // block_size * block_size
    if not complete:
        return np.arange(samples.size)
    blocks = samples[:complete].reshape(-1, block_size)
    starts = np.arange(0, complete, block_size)
    indices = np.stack(
        (
            starts,
            starts + blocks.argmin(axis=1),
            starts + blocks.argmax(axis=1),
            starts + block_size - 1,
        ),
        axis=1,
    )
    gaps = ~np.isfinite(blocks).all(axis=1)
    if gaps.any():
        # A nonfinite value must still break the trace at its original timestamp.
        keep = np.repeat(gaps, block_size)
        keep[indices[~gaps].ravel()] = True
        indices = np.flatnonzero(keep)
    else:
        indices.sort(axis=1)
        flattened = indices.ravel()
        indices = flattened[np.r_[True, flattened[1:] != flattened[:-1]]]
    return np.concatenate((indices, np.arange(complete, samples.size)))


class RecordingTrace(pg.PlotDataItem):
    """Plot a recording while retaining full samples for clipping and close zooms."""

    def __init__(self, plot: pg.PlotWidget, clipping: TraceClipping):
        super().__init__(pen=pg.mkPen("k", width=1), connect="finite")
        self._clipping = clipping
        self._recorded: tuple[np.ndarray, np.ndarray] | None = None
        self._render_samples: tuple[np.ndarray, np.ndarray] | None = None
        self._ordered_times = False
        self._block_size = 0
        self._sample_items: tuple[pg.PlotCurveItem, pg.ScatterPlotItem] | None = None
        self._sample_view_width = 0.0
        self._sample_window: tuple[int, int, float] | None = None
        self._skip_connected_update = False
        self._connected_clipping_pending = False
        self.baseline = pg.InfiniteLine(
            pos=0, angle=0, pen=pg.mkPen((119, 119, 119, 85), style=Qt.PenStyle.DashLine)
        )
        self.baseline.setParentItem(self)
        self.baseline.setZValue(-1)
        self.baseline.hide()
        plot.addItem(self)

    def set_samples(self, times: np.ndarray, samples: np.ndarray) -> None:
        self._recorded = (times, samples)
        self._ordered_times = bool(
            np.isfinite(times).all() and (times[1:] >= times[:-1]).all()
        )
        has_times = bool(times.size) and (
            self._ordered_times or bool(np.isfinite(times).any())
        )
        self.baseline.setVisible(has_times)
        self._block_size = 0
        self._update_resolution()

    def update_clipping(self, *, refresh_connected: bool = False) -> None:
        if self._render_samples is not None:
            self._sample_window = None
            self._update_sample_display()
            self._connected_clipping_pending = True
            if refresh_connected or self.curve.opacity() != 0:
                self._refresh_connected_data()

    def _refresh_connected_data(self) -> None:
        if self._connected_clipping_pending and self._render_samples is not None:
            times, samples = self._render_samples
            self._connected_clipping_pending = False
            self.setData(times, self._clipping.clip_samples(samples))

    def getData(self) -> tuple[np.ndarray, np.ndarray] | tuple[None, None]:
        # Explicit data queries still see the current display clipping.
        self._refresh_connected_data()
        return super().getData()

    def getOriginalDataset(self) -> tuple[np.ndarray, np.ndarray] | tuple[None, None]:
        """Return the full waveform before view clipping or point reduction."""
        if self._recorded is None:
            return None, None
        times, samples = self._recorded
        return times, self._clipping.clip_samples(samples)

    def viewRangeChanged(self, vb=None, ranges=None, changed=None) -> None:
        time_changed = changed is None or changed[0]
        if time_changed and self._update_resolution():
            return
        if time_changed:
            self._update_sample_display()
        # Let pyqtgraph invalidate its range cache without refreshing the hidden line.
        self._skip_connected_update = self.curve.opacity() == 0
        try:
            super().viewRangeChanged(vb, ranges, changed)
        finally:
            self._skip_connected_update = False
        if self.curve.opacity() != 0:
            self._refresh_connected_data()

    def updateItems(self, styleUpdate: bool = True) -> None:
        if not getattr(self, "_skip_connected_update", False):
            super().updateItems(styleUpdate)

    def viewTransformChanged(self) -> None:
        super().viewTransformChanged()
        # Resizing the plot can change the point budget without changing its range.
        view = self.getViewBox()
        if view is not None and view.width() != self._sample_view_width:
            if self._update_resolution():
                return
            was_showing_stems = self.curve.opacity() == 0
            self._update_sample_display()
            if was_showing_stems and self.curve.opacity() != 0:
                self._refresh_connected_data()
                super().viewRangeChanged()

    def _update_sample_display(self) -> None:
        """Switch to baseline stems once adjacent samples have room for a dot."""
        view = self.getViewBox()
        recorded = self._recorded
        if view is None or recorded is None:
            self._hide_sample_display()
            return

        width = self._sample_view_width = view.width()
        if width < 1 or self._block_size != 1 or not self._ordered_times:
            self._hide_sample_display()
            return
        if view.autoRangeEnabled()[0]:
            self._hide_sample_display()
            return

        times, samples = recorded
        domain = view.viewRect()
        start = bisect_left(times, domain.left())
        stop = bisect_right(times, domain.right())
        # Skip the per-sample work when the visible samples cannot all fit.
        if stop <= start or (stop - start - 1) * MIN_SAMPLE_SPACING_PX > width:
            self._hide_sample_display()
            return

        spacing = MIN_SAMPLE_SPACING_PX * domain.width() / width
        cached = self._sample_window
        if cached is not None and cached[:2] == (start, stop):
            # The viewport can move without revealing or hiding any samples.
            self._set_sample_display_visible(cached[2] >= spacing)
            return

        finite = np.isfinite(samples[start:stop])
        visible_times = times[start:stop][finite]
        minimum_gap = float(np.diff(visible_times).min(initial=np.inf))
        if not visible_times.size or minimum_gap < spacing:
            self._hide_sample_display()
            return

        if self._sample_items is None:
            stems = pg.PlotCurveItem(
                parent=self, pen=pg.mkPen("k", width=1), connect="pairs"
            )
            dots = pg.ScatterPlotItem(size=5, brush=pg.mkBrush("k"), pen=None)
            dots.setParentItem(self)
            # Keep sample dots passive so analysis clicks still reach the plot.
            dots.setEnabled(False)
            self._sample_items = stems, dots
        stems, dots = self._sample_items
        voltages = self._clipping.clip_samples(samples[start:stop][finite])
        stem_voltages = np.zeros(2 * voltages.size)
        stem_voltages[1::2] = voltages
        stems.setData(np.repeat(visible_times, 2), stem_voltages)
        dots.setData(x=visible_times, y=voltages)
        self._sample_window = (start, stop, minimum_gap)
        self._set_sample_display_visible(True)

    def _hide_sample_display(self) -> None:
        self._set_sample_display_visible(False)

    def _set_sample_display_visible(self, visible: bool) -> None:
        opacity = 0 if visible else 1
        if self._sample_items is not None and self.curve.opacity() != opacity:
            for item in self._sample_items:
                item.setVisible(visible)
            # Keep the connected curve's bounds available without painting it.
            self.curve.setOpacity(opacity)

    def _render_block_size(self, times: np.ndarray) -> int:
        view = self.getViewBox()
        if not self._ordered_times or view is None or view.width() < 1:
            return 1
        visible = times.size
        if not view.autoRangeEnabled()[0]:
            domain = view.viewRect()
            visible = bisect_right(times, domain.right()) - bisect_left(
                times, domain.left()
            )

        # Power-of-two buckets let nearby zoom levels and pans share one rendition.
        density = visible // int(view.width())
        return 2 ** (density.bit_length() - 1) if density >= 8 else 1

    def _update_resolution(self) -> bool:
        recorded = self._recorded
        if recorded is None:
            return False
        times, samples = recorded
        block_size = self._render_block_size(times)
        if block_size == self._block_size:
            return False

        self._block_size = block_size
        if block_size > 1:
            # Keep the actual extremes even when clipping makes several samples tie.
            indices = trace_render_indices(samples, block_size)
            times, samples = times[indices], samples[indices]
        self._render_samples = (times, samples)
        self.update_clipping(refresh_connected=True)
        return True

    def clear(self) -> None:
        self._recorded = None
        self._render_samples = None
        self._sample_window = None
        self._connected_clipping_pending = False
        self._hide_sample_display()
        self.baseline.hide()
        super().clear()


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
                self.curves.append(RecordingTrace(self._plot, self._clipping))
                label = pg.TextItem(pin, color="k", anchor=(1, 0.5))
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
