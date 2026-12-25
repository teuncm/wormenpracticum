"""Plot the peak voltage of successive stimuli on one recording pin."""

import pandas as pd
from PySide6.QtWidgets import QVBoxLayout, QWidget

from app.feature.analysis.stimulus_peaks import Measurement, StimulusPeaks
from app.shared.plot_axis import PlotAxis
from app.shared.plot_navigation import HorizontalViewBox
from app.shared.view_helpers import create_plot_widget, create_result_points


class StimulusNumberAxis(PlotAxis):
    """Keep automatic tick spacing, down to a single stimulus."""

    def tickSpacing(self, minVal, maxVal, size):
        levels = super().tickSpacing(minVal, maxVal, size)
        return [
            (step, offset) for step, offset in levels if float(step).is_integer()
        ] or [(1, 0)]


class TetanusResponsePlot(QWidget):
    """Track the selected measurement in each selected stimulus window."""

    def __init__(self) -> None:
        super().__init__()
        self._mode = Measurement.MAXIMUM

        self._pin: int | None = None
        self._view_box = HorizontalViewBox()
        self._view_box.setLimits(minXRange=1)
        axis = StimulusNumberAxis("bottom")
        axis.enableAutoSIPrefix(False)
        frame, self.plot_widget = create_plot_widget(
            title="Response by stimulus",
            x_label="Stimulus number",
            y_label="Response (maximum)",
            y_units="V",
            view_box=self._view_box,
            csv_data=self._csv_data,
            axis_items={"bottom": axis},
        )
        self.points = create_result_points(self._peak_tooltip)
        self.plot_widget.addItem(self.points)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(frame)

    def set_peaks(
        self,
        measurements: list[StimulusPeaks],
        *,
        mode: Measurement,
        threshold_v: float | None = None,
        pin: int | None = None,
        recording_loaded: bool = True,
        preserve_range: bool = False,
    ) -> None:
        """Keep the original stimulus numbers, including gaps in the selection."""
        self._mode = mode
        self._pin = pin
        self.plot_widget.setLabel("left", f"Response ({mode.value.lower()})", units="V")

        # Keep the recording's axis when the detection range has no valid peaks.
        axis = self.plot_widget.getAxis("bottom")
        if not recording_loaded:
            axis.setTicks([[(n, str(n)) for n in range(1, 17)]])
            self._view_box.fit_x(0.5, 16.5)
        else:
            axis.setTicks(None)

        numbers = []
        voltages = []
        times = []
        for measurement in measurements:
            peak = mode.measure(measurement.extrema)
            if peak is None or not mode.passes_threshold(peak[1], threshold_v):
                continue

            time_s, voltage_v = peak
            numbers.append(measurement.response.number)
            voltages.append(voltage_v)
            times.append(time_s)

        if not numbers:
            self.points.clear()
            self._view_box.clear_navigation()
            return

        had_points = bool(self.points.getData()[0].size)
        self.points.setData(x=numbers, y=voltages, data=times)
        self._view_box.fit_y()

        if not preserve_range or not had_points:
            first = measurements[0].response.number
            last = measurements[-1].response.number
            self._view_box.fit_x(first - 0.5, last + 0.5)

    def _csv_data(self) -> pd.DataFrame:
        """Only single-sample measurements have a recording timestamp."""
        numbers, responses = self.points.getData()
        data = pd.DataFrame({
            "pin": self._pin,
            "stimulus": numbers.astype(int),
            "response_v": responses,
            "measurement": self._mode.value,
        })
        if self._mode is not Measurement.PEAK_TO_PEAK:
            data["recording_time_s"] = [point.data() for point in self.points.points()]
        return data

    def _peak_tooltip(self, x: float, y: float, data: float) -> str:
        """Retain the peak timestamp even though the x axis counts stimuli."""
        # Peak-to-peak spans two samples, so it has no single timestamp.
        time = (
            ""
            if self._mode is Measurement.PEAK_TO_PEAK
            else f"Time in recording: {data:.6g} s\n"
        )
        return f"Stimulus {x:g}\n{time}{self._mode.value}: {y:.6g} V"
