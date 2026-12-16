"""Draw sampled signals efficiently while preserving their sample coordinates."""

from bisect import bisect_left, bisect_right
from collections.abc import Callable

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPen

MIN_SAMPLE_SPACING_PX = 8


def trace_render_indices(samples: np.ndarray, block_size: int) -> np.ndarray:
    """Keep ordered endpoints and extrema, and keep every point around gaps."""
    complete = samples.size // block_size * block_size
    if not complete:
        return np.arange(samples.size)
    blocks = samples[:complete].reshape(-1, block_size)
    starts = np.arange(0, complete, block_size)
    lowest = blocks.argmin(axis=1)
    highest = blocks.argmax(axis=1)
    indices = np.stack(
        (starts, starts + lowest, starts + highest, starts + block_size - 1), axis=1
    )
    # argmin and argmax select NaN and infinite values, so a block is finite
    # exactly when both selected samples are. This avoids another full pass.
    rows = np.arange(len(blocks))
    gaps = ~(np.isfinite(blocks[rows, lowest]) & np.isfinite(blocks[rows, highest]))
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

    def __init__(
        self,
        clip_samples: Callable[[np.ndarray], np.ndarray] | None = None,
        *,
        pen: QPen | None = None,
        show_baseline: bool = True,
    ):
        trace_pen = pen if pen is not None else pg.mkPen(pg.getConfigOption("foreground"), width=1)
        super().__init__(pen=trace_pen, connect="finite")
        self._trace_pen = trace_pen
        self._clip = clip_samples
        self._recorded: tuple[np.ndarray, np.ndarray] | None = None
        self._render_samples: tuple[np.ndarray, np.ndarray] | None = None
        self._ordered_times = False
        self._block_size = 0
        self._render_start = 0
        self._render_stop = 0
        self._sample_items: tuple[pg.PlotCurveItem, pg.ScatterPlotItem] | None = None
        self._sample_view_width = 0.0
        self._sample_window: tuple[int, int, float] | None = None
        self._skip_connected_update = False
        self._connected_clipping_pending = False
        self.baseline = create_zero_baseline() if show_baseline else None
        if self.baseline is not None:
            self.baseline.setParentItem(self)
            self.baseline.hide()

    def _clip_samples(self, samples: np.ndarray) -> np.ndarray:
        return self._clip(samples) if self._clip is not None else samples

    def set_trace_color(self, foreground: QColor) -> None:
        """Apply the theme color while retaining the opacity of overlays."""
        color = QColor(foreground)
        color.setAlpha(self._trace_pen.color().alpha())
        self._trace_pen.setColor(color)
        self.setPen(self._trace_pen)
        if self._sample_items is not None:
            stems, dots = self._sample_items
            stems.setPen(self._trace_pen)
            dots.setBrush(pg.mkBrush(color))

    def set_samples(self, times: np.ndarray, samples: np.ndarray) -> None:
        self._recorded = (times, samples)
        self._ordered_times = bool(
            np.isfinite(times).all() and (times[1:] >= times[:-1]).all()
        )
        has_times = bool(times.size) and (
            self._ordered_times or bool(np.isfinite(times).any())
        )
        if self.baseline is not None:
            self.baseline.setVisible(has_times)
        self._block_size = 0
        self._update_resolution()

    def nearest_sample(self, time_s: float) -> tuple[float, float] | None:
        """Search the original samples without allocating or crossing a selection gap."""
        if self._recorded is None or not self._ordered_times:
            return None
        times, samples = self._recorded
        if not times.size or time_s < times[0] or time_s > times[-1]:
            return None

        index = int(times.searchsorted(time_s))
        if index and times[index] != time_s:
            # Disjoint runs are separated by a repeated time and a NaN voltage.
            if not np.isfinite(samples[index - 1]):
                return None
            if time_s - times[index - 1] <= times[index] - time_s:
                index -= 1
        if not np.isfinite(samples[index]):
            return None
        return float(times[index]), float(samples[index])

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
            self.setData(times, self._clip_samples(samples))

    def getData(self) -> tuple[np.ndarray, np.ndarray] | tuple[None, None]:
        # Explicit data queries still see the current display clipping.
        self._refresh_connected_data()
        return super().getData()

    def getOriginalDataset(self) -> tuple[np.ndarray, np.ndarray] | tuple[None, None]:
        """Return the full waveform before view clipping or point reduction."""
        if self._recorded is None:
            return super().getOriginalDataset()
        times, samples = self._recorded
        return times, self._clip_samples(samples)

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
        if isinstance(view, pg.ViewBox) and view.width() != self._sample_view_width:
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
        if not isinstance(view, pg.ViewBox):
            self._hide_sample_display()
            return

        width = self._sample_view_width = view.width()
        if width < 1:
            self._hide_sample_display()
            return
        if view.autoRangeEnabled()[0]:
            self._hide_sample_display()
            return

        domain = view.viewRect()
        bounds = self._sample_bounds(domain.left(), domain.right())
        if bounds is None:
            self._hide_sample_display()
            return
        start, stop = bounds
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

        times, samples = self._read_samples(start, stop)
        finite = np.isfinite(samples)
        visible_times = times[finite]
        minimum_gap = float(np.diff(visible_times).min(initial=np.inf))
        if not visible_times.size or minimum_gap < spacing:
            self._hide_sample_display()
            return

        if self._sample_items is None:
            stems = pg.PlotCurveItem(
                parent=self, pen=self._trace_pen, connect="pairs"
            )
            dots = pg.ScatterPlotItem(
                size=5, brush=pg.mkBrush(self._trace_pen.color()), pen=None
            )
            dots.setParentItem(self)
            # Keep sample dots passive so analysis clicks still reach the plot.
            dots.setEnabled(False)
            self._sample_items = stems, dots
        stems, dots = self._sample_items
        voltages = self._clip_samples(samples[finite])
        stem_voltages = np.zeros(2 * voltages.size)
        stem_voltages[1::2] = voltages
        stems.setData(np.repeat(visible_times, 2), stem_voltages)
        dots.setData(x=visible_times, y=voltages)
        self._sample_window = (start, stop, minimum_gap)
        self._set_sample_display_visible(True)

    def _sample_bounds(self, left: float, right: float) -> tuple[int, int] | None:
        if self._recorded is None or self._block_size != 1 or not self._ordered_times:
            return None
        times = self._recorded[0]
        return bisect_left(times, left), bisect_right(times, right)

    def _read_samples(self, start: int, stop: int) -> tuple[np.ndarray, np.ndarray]:
        assert self._recorded is not None
        times, samples = self._recorded
        return times[start:stop], samples[start:stop]

    def _hide_sample_display(self) -> None:
        self._set_sample_display_visible(False)

    def _set_sample_display_visible(self, visible: bool) -> None:
        opacity = 0 if visible else 1
        if self._sample_items is not None and self.curve.opacity() != opacity:
            for item in self._sample_items:
                item.setVisible(visible)
            # Keep the connected curve's bounds available without painting it.
            self.curve.setOpacity(opacity)

    def _visible_samples(self, times: np.ndarray) -> tuple[int, int, int]:
        """Find the visible sample interval and a stable reduction factor."""
        view = self.getViewBox()
        if not self._ordered_times or not isinstance(view, pg.ViewBox) or view.width() < 1:
            return 0, times.size, 1
        start, stop = 0, times.size
        if not view.autoRangeEnabled()[0]:
            domain = view.viewRect()
            start = bisect_left(times, domain.left())
            stop = bisect_right(times, domain.right())

        # Power-of-two buckets let nearby zoom levels and pans share one rendition.
        density = (stop - start) // int(view.width())
        block_size = 2 ** (density.bit_length() - 1) if density >= 8 else 1
        return start, stop, block_size

    def _update_resolution(self) -> bool:
        recorded = self._recorded
        if recorded is None:
            return False
        times, samples = recorded
        start, stop, block_size = self._visible_samples(times)
        if (
            block_size == self._block_size
            and self._render_start <= max(0, start - 1)
            and self._render_stop >= min(times.size, stop + 1)
        ):
            return False

        # Cache nearby samples for panning. Align blocks to the recording so
        # crossing a cache boundary never changes which extrema are drawn.
        margin = max(block_size, (stop - start) // 4)
        self._render_start = max(0, (start - margin) // block_size * block_size)
        self._render_stop = min(
            times.size, (stop + margin + block_size - 1) // block_size * block_size
        )
        times = times[self._render_start : self._render_stop]
        samples = samples[self._render_start : self._render_stop]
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
        if self.baseline is not None:
            self.baseline.hide()
        super().clear()


class HeldSampleTrace(RecordingTrace):
    """Draw exact held levels and recover individual samples only when zoomed in."""

    def __init__(self, samples: np.ndarray, rate: float, *, pen: QPen):
        super().__init__(pen=pen, show_baseline=False)
        self._sample_count = samples.size
        self._rate = rate
        # Retain only the level changes, even for long sequences of constant samples.
        self._starts = np.r_[0, np.flatnonzero(samples[1:] != samples[:-1]) + 1]
        self._levels = samples[self._starts]
        edges = np.r_[self._starts, self._sample_count] / rate
        self.setData(edges, self._levels, stepMode="center")

    def _sample_bounds(self, left: float, right: float) -> tuple[int, int]:
        indices = range(self._sample_count)
        return (
            bisect_left(indices, left, key=self._sample_time),
            bisect_right(indices, right, key=self._sample_time),
        )

    def _sample_time(self, index: int) -> float:
        return index / self._rate

    def _read_samples(self, start: int, stop: int) -> tuple[np.ndarray, np.ndarray]:
        indices = np.arange(start, stop)
        levels = np.searchsorted(self._starts, indices, side="right") - 1
        return indices / self._rate, self._levels[levels]


def create_zero_baseline() -> pg.InfiniteLine:
    """Create the faint dashed voltage reference used by sampled plots."""
    baseline = pg.InfiniteLine(
        pos=0, angle=0, pen=pg.mkPen((119, 119, 119, 85), style=Qt.PenStyle.DashLine)
    )
    baseline.setZValue(-1)
    return baseline

