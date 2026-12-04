"""Plot the response to each measured stimulus and estimate its input threshold."""

from math import isfinite

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDoubleSpinBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.feature.analysis.io_recording import StimulusPeaks
from app.shared.plot_navigation import HorizontalViewBox
from app.shared.view_helpers import active_plot_item, create_plot_widget


class IOResponsePlot(QWidget):
    """Show the largest absolute response in the selected window for each stimulus."""

    def __init__(self) -> None:
        super().__init__()

        self._view_box = HorizontalViewBox()
        frame, self.plot_widget = create_plot_widget(
            title="Input–output response",
            x_label="Stimulation voltage",
            x_units="V",
            y_label="Response peak",
            y_units="V",
            view_box=self._view_box,
        )
        self.plot_widget.getAxis("bottom").enableAutoSIPrefix(False)
        self.plot_widget.getAxis("left").enableAutoSIPrefix(False)
        self.plot_widget.getViewBox().setMenuEnabled(False)
        self.plot_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)

        self.response_points = pg.ScatterPlotItem(
            size=9,
            pen=pg.mkPen("#234f77"),
            brush=pg.mkBrush("#397db4"),
            hoverable=True,
            tip=self._response_tip,
        )
        self.plot_widget.addItem(self.response_points)
        self.threshold_line = pg.InfiniteLine(
            angle=90, pen=pg.mkPen("#986416", width=2, style=Qt.PenStyle.DashLine)
        )
        self.threshold_line.hide()
        active_plot_item(self.plot_widget).addItem(
            self.threshold_line, ignoreBounds=True
        )

        self.minimum_peak = QDoubleSpinBox()
        self.minimum_peak.setDecimals(6)
        self.minimum_peak.setRange(0, 1_000_000)
        self.minimum_peak.setSingleStep(0.001)
        self.minimum_peak.setSuffix(" V")
        self.minimum_peak.setSpecialValueText("Not set")
        self.minimum_peak.setToolTip(
            "Set an absolute response peak above the noise. "
            "The threshold is the lowest tested stimulation voltage that meets it."
        )
        self.minimum_peak.setAccessibleName("Minimum response peak")
        self.minimum_peak.valueChanged.connect(self._update_threshold)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self._empty_message = ""

        control_row = QHBoxLayout()
        control_row.addWidget(QLabel("Minimum response peak"))
        control_row.addWidget(self.minimum_peak)
        control_row.addStretch()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(frame, 1)
        layout.addLayout(control_row)
        layout.addWidget(self.status)

    def set_peaks(
        self,
        measurements: list[StimulusPeaks],
        *,
        has_bounds: bool,
        preserve_range: bool = False,
    ) -> None:
        """Use recorded output voltages and finite filtered samples within both bounds."""
        measured = [
            (measurement, voltage)
            for measurement in measurements
            if (voltage := measurement.response.stimulus_voltage_v) is not None
            and isfinite(voltage)
        ]
        points = []
        if has_bounds:
            for measurement, voltage in measured:
                peak = measurement.amplitude_v
                if peak is not None:
                    points.append(
                        {"pos": (voltage, peak), "data": measurement.response.number}
                    )

        if not measured:
            self._empty_message = "Recorded stimulation voltages are required."
        elif not has_bounds:
            self._empty_message = "Set the detection start and end to plot responses."
        else:
            self._empty_message = "No finite responses in the detection window."

        had_points = bool(self.response_points.points().size)
        self.response_points.setData(points)
        if not points:
            self._view_box.clear_navigation()
        elif not preserve_range or not had_points:
            self._view_box.fit_data()

        self.minimum_peak.setEnabled(bool(points))
        self._update_threshold()

    def _update_threshold(self, *_args) -> None:
        """Mark the lowest tested stimulus meeting the user-supplied response criterion."""
        self.threshold_line.hide()
        voltages, peaks = self.response_points.getData()
        criterion = self.minimum_peak.value()
        if not voltages.size:
            self.status.setText(self._empty_message)
        elif criterion == 0:
            self.status.setText(
                "Set a minimum response peak to estimate the threshold."
            )
        else:
            qualifying = voltages[peaks >= criterion]
            if qualifying.size:
                threshold = float(qualifying.min())
                self.threshold_line.setValue(threshold)
                self.threshold_line.show()
                self.status.setText(
                    f"Estimated threshold: {threshold:.6g} V (lowest tested)"
                )
            else:
                self.status.setText(
                    "No tested voltage meets the minimum response peak."
                )

    @staticmethod
    def _response_tip(x: float, y: float, stimulus_number: int) -> str:
        return f"Stimulus {stimulus_number}\nStimulation: {x:.6g} V\nResponse peak: {y:.6g} V"
