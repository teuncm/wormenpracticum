from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QHBoxLayout, QWidget

from app.shared.constants import (
    DEFAULT_ANALYSIS_SCALE_V,
    DEFAULT_LIMIT_V,
    DEFAULT_PIN_SPACING_MM,
    MAX_STIMULUS_VOLTAGE_V,
)
from app.shared.view_helpers import Blocker, double_spin_helper, setup_ui_custom
from app.ui.generated.preferences_window import Ui_PreferencesWindow


class PreferencesView(QWidget):
    font_size_changed = Signal(int)
    analysis_scale_changed = Signal(float, bool)
    pin_spacing_changed = Signal(float)
    stimulus_voltage_limit_changed = Signal(float)

    def __init__(self):
        super().__init__()

        self.ui = Ui_PreferencesWindow()
        self.ui.setupUi(self)

        self.start_maximized = QCheckBox("Start maximized")
        self.ui.formLayout.addRow(self.start_maximized)

        self.analysis_scale_spin = QDoubleSpinBox()
        double_spin_helper(
            self.analysis_scale_spin, DEFAULT_ANALYSIS_SCALE_V, 0.000001, 1000, 0.001, decimals=6
        )
        self.analysis_scale_spin.setPrefix("±")
        self.analysis_scale_spin.setSuffix(" V")
        self.analysis_scale_spin.setToolTip("Voltage range per pin at 1× vertical zoom.")
        self.analysis_scale_auto = QCheckBox("Auto")
        self.set_analysis_scale(DEFAULT_ANALYSIS_SCALE_V, True)

        scale_row = QHBoxLayout()
        scale_row.addWidget(self.analysis_scale_spin, 1)
        scale_row.addWidget(self.analysis_scale_auto)
        self.ui.formLayout.addRow("Analysis scale", scale_row)

        self.pin_spacing_spin = QDoubleSpinBox()
        double_spin_helper(
            self.pin_spacing_spin, DEFAULT_PIN_SPACING_MM, 0.001, 1000, 0.1, decimals=3
        )
        self.pin_spacing_spin.setSuffix(" mm")
        self.pin_spacing_spin.setKeyboardTracking(False)
        self.ui.formLayout.addRow("Adjacent pin spacing", self.pin_spacing_spin)

        self.stimulus_voltage_limit_spin = QDoubleSpinBox()
        double_spin_helper(
            self.stimulus_voltage_limit_spin, DEFAULT_LIMIT_V, 0.0001, MAX_STIMULUS_VOLTAGE_V, 0.1
        )
        self.stimulus_voltage_limit_spin.setSuffix(" V")
        self.stimulus_voltage_limit_spin.setKeyboardTracking(False)
        self.ui.formLayout.addRow("Maximum stimulus voltage", self.stimulus_voltage_limit_spin)

        setup_ui_custom(self)

        self.ui.fontSizeSpinBox.valueChanged.connect(self.font_size_changed.emit)
        self.analysis_scale_spin.valueChanged.connect(self._analysis_scale_edited)
        self.analysis_scale_auto.toggled.connect(self._analysis_scale_edited)
        self.pin_spacing_spin.valueChanged.connect(self.pin_spacing_changed.emit)
        self.stimulus_voltage_limit_spin.valueChanged.connect(
            self.stimulus_voltage_limit_changed.emit
        )

    def set_analysis_scale(self, voltage: float, auto: bool) -> None:
        """Display a restored or fitted scale without committing a manual edit."""
        with Blocker(self.analysis_scale_spin, self.analysis_scale_auto):
            self.analysis_scale_spin.setValue(voltage)
            self.analysis_scale_auto.setChecked(auto)
            self.analysis_scale_spin.setDisabled(auto)

    def _analysis_scale_edited(self) -> None:
        auto = self.analysis_scale_auto.isChecked()
        self.analysis_scale_spin.setDisabled(auto)
        self.analysis_scale_changed.emit(self.analysis_scale_spin.value(), auto)

    def set_hardware_preferences(self, spacing_mm: float, limit_v: float) -> None:
        with Blocker(self.pin_spacing_spin, self.stimulus_voltage_limit_spin):
            self.pin_spacing_spin.setValue(spacing_mm)
            self.stimulus_voltage_limit_spin.setValue(limit_v)

    def font_size(self) -> int:
        return self.ui.fontSizeSpinBox.value()

    def set_font_size(self, point_size: int):
        with Blocker(self.ui.fontSizeSpinBox):
            self.ui.fontSizeSpinBox.setValue(point_size)
