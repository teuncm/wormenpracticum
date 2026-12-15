"""Plot the peak voltage of successive stimuli on one recording pin."""

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import QVBoxLayout, QWidget

from app.feature.analysis.stimulus_peaks import StimulusPeaks
from app.shared.plot_axis import PlotAxis
from app.shared.plot_navigation import HorizontalViewBox
from app.shared.view_helpers import create_plot_widget


class StimulusNumberAxis(PlotAxis):
    """Keep automatic tick spacing, down to a single stimulus."""

    def tickSpacing(self, minVal, maxVal, size):
        levels = super().tickSpacing(minVal, maxVal, size)
        return [(step, offset) for step, offset in levels if float(step).is_integer()] or [(1, 0)]


class TetanusResponsePlot(QWidget):
    """Track the signed maximum in each selected stimulus window."""

    def __init__(self) -> None:
        super().__init__()

        self._view_box = HorizontalViewBox()
        self._view_box.setLimits(minXRange=1)
        axis = StimulusNumberAxis("bottom")
        axis.enableAutoSIPrefix(False)
        frame, self.plot_widget = create_plot_widget(
            title="Peak voltage by stimulus",
            x_label="Stimulus number",
            y_label="Peak voltage",
            y_units="V",
            view_box=self._view_box,
            axis_items={"bottom": axis},
        )
        color = pg.mkColor("#397db4")
        self.curve = self.plot_widget.plot(pen=pg.mkPen(color))
        self.points = pg.ScatterPlotItem(
            size=7, pen=None, brush=color, hoverable=True, hoverSize=11,
            tip=self._peak_tooltip,
        )
        self.points.setZValue(10)
        self.plot_widget.addItem(self.points)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(frame)

    def set_peaks(
        self, measurements: list[StimulusPeaks], *, preserve_range: bool = False
    ) -> None:
        """Keep the original stimulus numbers, including gaps in the selection."""
        numbers = []
        voltages = []
        times = []
        for measurement in measurements:
            peak = measurement.extrema.get("max")
            if peak is None:
                continue

            time_s, voltage_v = peak
            numbers.append(measurement.response.number)
            voltages.append(voltage_v)
            times.append(time_s)

        if not numbers:
            self.curve.clear()
            self.points.clear()
            self._view_box.clear_navigation()
            return

        # Do not connect across hidden stimuli or windows with no finite samples.
        had_points = bool(self.points.getData()[0].size)
        connections = np.diff(numbers, append=numbers[-1]) == 1
        self.curve.setData(numbers, voltages, connect=connections)
        self.points.setData(x=numbers, y=voltages, data=times)

        if not preserve_range or not had_points:
            self._view_box.fit_data()
            first = measurements[0].response.number
            last = measurements[-1].response.number
            self._view_box.fit_x(first - 0.5, last + 0.5)

    @staticmethod
    def _peak_tooltip(x: float, y: float, data: float) -> str:
        """Retain the peak timestamp even though the x axis counts stimuli."""
        return (
            f"Stimulus {x:g}\n"
            f"Time in recording: {data:.6g} s\n"
            f"Peak voltage: {y:.6g} V"
        )
