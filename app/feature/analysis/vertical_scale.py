"""Shared amplitude and pin-baseline layout for analysis plots."""

from collections.abc import Iterable, Sequence

import numpy as np
import pandas as pd
import pyqtgraph as pg
from PySide6.QtWidgets import QFrame

from app.shared.constants import ANALYSIS_MAX_ZOOM
from app.shared.plot_navigation import limit_sample_zoom
from app.shared.plot_zoom_control import LogarithmicZoomControl
from app.shared.recording_metadata import recording_sample_rate
from app.shared.view_helpers import create_plot_widget


class VerticalZoomControl(LogarithmicZoomControl):
    """Magnify traces logarithmically relative to their fitted voltage range."""

    def __init__(self) -> None:
        super().__init__(1, ANALYSIS_MAX_ZOOM)
        self._base_amplitude = 1.0
        self.setToolTip("Vertical zoom. 1× restores the fitted voltage range.")
        self.setEnabled(False)

    def fit_amplitude(
        self, data: pd.DataFrame, channels: Sequence[str], channel_count: int
    ) -> None:
        """Fit each channel directly without materializing a matrix of all samples."""
        columns = (data[channel].to_numpy(dtype=float) for channel in channels)
        self._base_amplitude = default_total_amplitude(columns, channel_count)

    @property
    def visible_amplitude(self) -> float:
        """Derive the range from the base value without compounding slider changes."""
        return self._base_amplitude / self.factor


def create_analysis_trace_plot(
    *, x_label: str = "Time", view_box: pg.ViewBox | None = None
) -> tuple[QFrame, pg.PlotWidget, VerticalZoomControl]:
    """Give the trace plot and its vertical zoom slider a shared frame."""
    control = VerticalZoomControl()
    frame, plot = create_plot_widget(
        x_label=x_label,
        x_units="s",
        y_label="Voltage",
        y_units="V",
        view_box=view_box,
        left_widget=control,
    )

    return frame, plot, control


def set_sample_zoom_limit(
    plot: pg.PlotWidget, data: pd.DataFrame | None, metadata: dict
) -> None:
    """Keep the visible time span at least twenty sample periods when possible."""
    rate = None
    if data is not None and not data.empty:
        try:
            rate = recording_sample_rate(data, metadata.get("sample_rate_hz"))
        except (ValueError, TypeError):
            pass
    limit_sample_zoom(plot.getViewBox(), rate)


def default_total_amplitude(
    values: np.ndarray | Iterable[np.ndarray], channel_count: int
) -> float:
    """Return a finite default total span that contains centered pin traces.

    Use the largest absolute voltage so constant DC traces remain visible around
    the zero reference. The margin and minimum keep all-NaN and constant data
    usable, while multiplying by the visible channel count preserves per-pin
    spacing as the total span grows.
    """
    arrays = (values,) if isinstance(values, np.ndarray) else values
    extent = 0.0
    for array in arrays:
        numeric = np.asarray(array, dtype=float)
        finite = np.isfinite(numeric)
        if not finite.all():
            numeric = numeric[finite]
        # Reduce the finite samples without allocating their absolute values.
        minimum = float(numeric.min(initial=0))
        maximum = float(numeric.max(initial=0))
        extent = max(extent, -minimum, maximum)
    return max(0.001, 2 * extent * 1.2) * max(1, int(channel_count))


def vertical_pin_layout(
    amplitude: float, channel_count: int
) -> tuple[float, list[float]]:
    """Return equal pin spacing and zero-based offsets for the visible pins."""
    count = max(1, int(channel_count))
    spacing = float(amplitude) / count
    return spacing, [rank * spacing for rank in range(count)]


def position_stacked_traces(
    curves: Sequence[pg.PlotDataItem],
    labels: list[pg.TextItem],
    offsets: list[float],
) -> None:
    """Move pin baselines while keeping the recorded sample arrays intact."""
    for curve, label, offset in zip(curves, labels, offsets, strict=True):
        if curve.pos().y() != offset:
            curve.setPos(0, offset)
        if label.pos().y() != offset:
            label.setPos(label.pos().x(), offset)


def apply_vertical_range(
    plot_widget: pg.PlotWidget, amplitude: float, count: int
) -> None:
    """Set a centered total y span and keep future data from rescaling it."""
    visible_count = max(1, int(count))
    plot_widget.enableAutoRange(axis=pg.ViewBox.YAxis, enable=False)
    plot_widget.getViewBox().setYRange(
        -amplitude / (2 * visible_count),
        amplitude * (1 - 1 / (2 * visible_count)),
        padding=0,
    )
