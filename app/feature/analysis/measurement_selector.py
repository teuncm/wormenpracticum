"""Shared measurement dropdown for the three analysis forms."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QFormLayout

from app.feature.analysis.analysis_model import AnalysisModel
from app.feature.analysis.analysis_settings import DEFAULT_MEASUREMENTS
from app.feature.analysis.stimulus_peaks import Measurement
from app.shared.view_helpers import Blocker


class MeasurementSelector(QComboBox):
    """Translate the selected extrema into voltage or timing measurements."""

    changed = Signal()

    def __init__(self, form: QFormLayout, analysis: str):
        super().__init__()
        self.analysis = analysis
        self._model: AnalysisModel | None = None
        self._choices = tuple(Measurement)
        for choice in self._choices:
            if analysis == "speed" and choice is Measurement.PEAK_TO_PEAK:
                self.addItem("Average peak")
            else:
                self.addItem(choice.value)

        self.setAccessibleName("Measurement")
        self.setCurrentIndex(self._choices.index(DEFAULT_MEASUREMENTS[analysis]))
        self.currentIndexChanged.connect(self._select)
        form.addRow("Measurement", self)
        if analysis == "speed":
            self.setToolTip("Average peak uses the midpoint of the maximum and minimum times.")
        else:
            self.setToolTip("Peak-to-peak is the maximum voltage minus the minimum voltage.")

    @property
    def measurement(self) -> Measurement:
        return self._choices[self.currentIndex()]

    def bind(self, model: AnalysisModel) -> None:
        self._model = model
        model.measurement_changed.connect(self._restore)
        self._restore(self.analysis, model.measurement(self.analysis))

    def restore(self, choice: Measurement) -> None:
        with Blocker(self):
            self.setCurrentIndex(self._choices.index(choice))

    def _select(self) -> None:
        if self._model is None:
            self.changed.emit()
        else:
            self._model.set_measurement(self.analysis, self.measurement)

    def _restore(self, analysis: str, choice: Measurement) -> None:
        if analysis == self.analysis:
            self.restore(choice)
            self.changed.emit()
