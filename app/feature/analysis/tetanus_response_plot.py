"""Plot the measured response amplitude across successive stimuli."""

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import QVBoxLayout, QWidget

from app.feature.analysis.region_selection import PinExtremum
from app.shared.plot_navigation import HorizontalViewBox
from app.shared.view_helpers import create_plot_widget


class TetanusResponsePlot(QWidget):
    """Track one peak magnitude per stimulus for each displayed pin."""

    def __init__(self) -> None:
        super().__init__()

        self._view_box = HorizontalViewBox()
        frame, self.plot_widget = create_plot_widget(
            title="Peak amplitude over time",
            x_label="Time in recording",
            x_units="s",
            y_label="Peak amplitude",
            y_units="V",
            view_box=self._view_box,
        )
        self._curves: dict[int, pg.PlotDataItem] = {}
        self.points = pg.ScatterPlotItem(
            size=7, pen=None, hoverable=True, hoverSize=11, tip=self._peak_tooltip
        )
        self.points.setZValue(10)
        self.plot_widget.addItem(self.points)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(frame)

    def set_peaks(
        self, extrema: list[PinExtremum], *, preserve_range: bool = False
    ) -> None:
        """Reuse the bounded measurements and keep their original timestamps."""
        peaks_by_pin: dict[int, dict[int, PinExtremum]] = {}
        for extremum in extrema:
            peaks = peaks_by_pin.setdefault(extremum.rank, {})
            previous = peaks.get(extremum.stimulus)
            if previous is None or (
                abs(extremum.voltage_v), -extremum.time_s
            ) > (abs(previous.voltage_v), -previous.time_s):
                peaks[extremum.stimulus] = extremum

        for rank in self._curves.keys() - peaks_by_pin.keys():
            self.plot_widget.removeItem(self._curves.pop(rank))

        had_points = bool(self.points.getData()[0].size)
        spots = []
        for rank, peaks in peaks_by_pin.items():
            stimuli = sorted(peaks)
            ordered = [peaks[number] for number in stimuli]
            times = np.array([peak.time_s for peak in ordered])
            amplitudes = np.array([abs(peak.voltage_v) for peak in ordered])

            # Leave a gap when a stimulus is hidden or has no usable samples.
            connections = np.diff(stimuli, append=stimuli[-1]) == 1
            color = pg.intColor(rank, hues=11, values=2, minValue=155, maxValue=225)
            if rank not in self._curves:
                self._curves[rank] = self.plot_widget.plot(pen=pg.mkPen(color))
            self._curves[rank].setData(times, amplitudes, connect=connections)

            brush = pg.mkBrush(color)
            spots.extend(
                {"pos": (time, amplitude), "brush": brush, "data": peak}
                for time, amplitude, peak in zip(times, amplitudes, ordered, strict=True)
            )

        self.points.setData(spots)
        if not spots:
            self._view_box.clear_navigation()
        elif not preserve_range or not had_points:
            self._view_box.fit_data()

    @staticmethod
    def _peak_tooltip(x: float, y: float, data: PinExtremum) -> str:
        """Identify the pin and stimulus and include the signed voltage."""
        return (
            f"{data.pin} · Stimulus {data.stimulus}\n"
            f"Time in recording: {x:.6g} s\n"
            f"Peak amplitude: {y:.6g} V ({data.voltage_v:+.6g} V recorded)"
        )
