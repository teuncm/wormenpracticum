"""Plot the response to each measured stimulus."""

from math import isfinite

import pandas as pd
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from app.feature.analysis.stimulus_peaks import Measurement, StimulusPeaks
from app.shared.plot_navigation import HorizontalViewBox
from app.shared.view_helpers import (
    create_plot_widget,
    create_result_points,
    set_optional_text,
)


class IOResponsePlot(QWidget):
    """Show the selected response measurement in the detection window for each stimulus."""

    def __init__(self) -> None:
        super().__init__()
        self._mode = Measurement.ABSOLUTE

        self._pin: int | None = None
        self._view_box = HorizontalViewBox()
        frame, self.plot_widget = create_plot_widget(
            title="Input–output response",
            x_label="Stimulation voltage",
            x_units="V",
            y_label="Response (maximum absolute)",
            y_units="V",
            view_box=self._view_box,
            csv_data=self._csv_data,
        )

        self.response_points = create_result_points(self._response_tip)
        self.plot_widget.addItem(self.response_points)

        self.status = QLabel()
        self.status.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(frame, 1)
        layout.addWidget(self.status)

    def set_peaks(
        self,
        measurements: list[StimulusPeaks],
        *,
        mode: Measurement,
        threshold_v: float | None = None,
        pin: int | None = None,
        has_bounds: bool,
        preserve_range: bool = False,
    ) -> None:
        """Use recorded output voltages and finite filtered samples within both bounds."""
        self._mode = mode
        self._pin = pin
        self.plot_widget.setLabel("left", f"Response ({mode.value.lower()})", units="V")
        measured = [
            (measurement, voltage)
            for measurement in measurements
            if (voltage := measurement.response.stimulus_voltage_v) is not None
            and isfinite(voltage)
        ]
        points = []
        below_threshold = False
        if has_bounds:
            for measurement, voltage in measured:
                measured_point = mode.measure(measurement.extrema)
                if measured_point is not None:
                    if not mode.passes_threshold(measured_point[1], threshold_v):
                        below_threshold = True
                        continue
                    points.append(
                        {
                            "pos": (voltage, measured_point[1]),
                            "data": measurement.response.number,
                        }
                    )

        if points or not measurements or not has_bounds:
            message = ""
        elif not measured:
            message = "Recorded stimulation voltages are required."
        elif below_threshold:
            message = "No responses pass the threshold."
        else:
            message = "No finite responses in the detection window."

        had_points = bool(self.response_points.getData()[0].size)
        self.response_points.setData(points)
        if not points:
            self._view_box.clear_navigation()
        elif preserve_range and had_points:
            self._view_box.fit_y()
        else:
            self._view_box.fit_data()

        set_optional_text(self.status, message)

    def _csv_data(self) -> pd.DataFrame:
        """Keep repeated input voltages distinct by retaining stimulus numbers."""
        inputs, responses = self.response_points.getData()
        return pd.DataFrame({
            "pin": self._pin,
            "stimulus": [point.data() for point in self.response_points.points()],
            "stimulation_voltage_v": inputs,
            "response_v": responses,
            "measurement": self._mode.value,
        })

    def _response_tip(self, x: float, y: float, data: int) -> str:
        """Show the stimulus number, applied voltage, and measured response."""
        return f"Stimulus {data}\nStimulation: {x:.6g} V\n{self._mode.value}: {y:.6g} V"
