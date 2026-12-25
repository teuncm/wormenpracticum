"""Shared measurement dropdown for the three analysis forms."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout

from app.feature.analysis.analysis_model import AnalysisModel
from app.feature.analysis.analysis_names import Analysis
from app.feature.analysis.analysis_settings import DEFAULT_MEASUREMENTS, Threshold
from app.feature.analysis.stimulus_peaks import Measurement
from app.shared.view_helpers import Blocker


class MeasurementSelector(QComboBox):
    """Translate the selected extrema into voltage or timing measurements."""

    changed = Signal()

    def __init__(self, form: QFormLayout, analysis: Analysis):
        super().__init__()
        self.analysis = analysis
        self._model: AnalysisModel | None = None
        self._choices = tuple(Measurement)
        for choice in self._choices:
            if analysis == Analysis.SPEED and choice is Measurement.PEAK_TO_PEAK:
                self.addItem("Average peak")
            else:
                self.addItem(choice.value)

        self.setAccessibleName("Measurement")
        self.setCurrentIndex(self._choices.index(DEFAULT_MEASUREMENTS[analysis]))
        self.currentIndexChanged.connect(self._select)
        form.addRow("Measurement", self)

        self.threshold_enabled = QCheckBox("Threshold")
        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setAccessibleName("Detection threshold")
        self.threshold_spin.setSuffix(" V")
        self.threshold_spin.setRange(-1000, 1000)
        self.threshold_spin.setDecimals(2)
        self.threshold_spin.setSingleStep(0.01)
        self.threshold_spin.setKeyboardTracking(False)
        self._restore_threshold(Threshold())
        form.addRow(self.threshold_enabled, self.threshold_spin)

        self.threshold_enabled.toggled.connect(self._edit_threshold)
        self.threshold_spin.valueChanged.connect(self._edit_threshold)
        hint = "Show only values below the threshold for Minimum and above it for all other measurements."
        if analysis == Analysis.SPEED:
            hint += " Average peak uses the peak-to-peak voltage for this comparison."
        self.threshold_enabled.setToolTip(hint)
        self.threshold_spin.setToolTip(hint)

        if analysis == Analysis.SPEED:
            self.setToolTip("Average peak uses the midpoint of the maximum and minimum times.")
        else:
            self.setToolTip("Peak-to-peak is the maximum voltage minus the minimum voltage.")

    @property
    def measurement(self) -> Measurement:
        return self._choices[self.currentIndex()]

    def bind(self, model: AnalysisModel) -> None:
        self._model = model
        model.measurement_changed.connect(self._restore)
        model.threshold_changed.connect(self._threshold_changed)
        self.restore(model.measurement(self.analysis), model.threshold(self.analysis))

    def restore(self, choice: Measurement, threshold: Threshold) -> None:
        with Blocker(self):
            self.setCurrentIndex(self._choices.index(choice))
        self._restore_threshold(threshold)

    @property
    def threshold_v(self) -> float | None:
        return self.threshold_spin.value() if self.threshold_enabled.isChecked() else None

    def _restore_threshold(self, threshold: Threshold) -> None:
        with Blocker(self.threshold_enabled, self.threshold_spin):
            self.threshold_enabled.setChecked(threshold.enabled)
            self.threshold_spin.setValue(threshold.voltage_v)
            self.threshold_spin.setEnabled(threshold.enabled)

    def _edit_threshold(self) -> None:
        threshold = Threshold(self.threshold_enabled.isChecked(), self.threshold_spin.value())
        if self._model is None:
            self._threshold_changed(self.analysis, threshold)
        else:
            self._model.set_threshold(self.analysis, threshold)

    def _threshold_changed(self, analysis: Analysis, threshold: Threshold) -> None:
        if analysis == self.analysis:
            self._restore_threshold(threshold)
            self.changed.emit()

    def _select(self) -> None:
        if self._model is None:
            self.changed.emit()
        else:
            self._model.set_measurement(self.analysis, self.measurement)

    def _restore(self, analysis: Analysis, choice: Measurement) -> None:
        if analysis == self.analysis:
            with Blocker(self):
                self.setCurrentIndex(self._choices.index(choice))
            self.changed.emit()
