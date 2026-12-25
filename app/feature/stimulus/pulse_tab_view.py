from functools import partial

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QGridLayout, QLabel, QWidget

from app.feature.nidaq.nidaq_constants import NI_DAQ_MAX_OUTPUT_V
from app.feature.stimulus.pulse import Pulse
from app.shared.constants import (
    DEFAULT_PULSE_AMP_V,
    DEFAULT_PULSE_DUR_S,
    DESIGN_PREVIEW_RATE_HZ,
    DOUBLE_SPIN_MAX_S,
    DOUBLE_SPIN_PARSE_ROUND_DECIMALS,
    DOUBLE_SPIN_STEP_S,
    DOUBLE_SPIN_STEP_V,
)
from app.shared.view_helpers import Blocker, double_spin_helper, style_label

SAMPLE_PERIOD_MS = 1000 / DESIGN_PREVIEW_RATE_HZ


def _display_scale(field: str) -> float:
    """Display pulse times in milliseconds while keeping the model and drags in seconds."""
    return 1000.0 if field.endswith("_s") else 1.0


class PulseTabView(QWidget):
    segmentChanged = Signal()

    def __init__(self):
        super().__init__()

        layout = QGridLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        layout.addWidget(style_label(QLabel("Parameter"), point_size_increase=1), 0, 0)
        layout.addWidget(style_label(QLabel("Base"), point_size_increase=1), 0, 1)
        layout.addWidget(style_label(QLabel("Step"), point_size_increase=1), 0, 2)

        self.spinboxes = {}

        params = {
            "Amplitude (V)": ("amp_v", "step_amp_v"),
            "Start (ms)": ("start_s", "step_start_s"),
            "Duration (ms)": ("dur_s", "step_dur_s"),
        }

        defaults = {"amp_v": DEFAULT_PULSE_AMP_V, "start_s": 0.001, "dur_s": DEFAULT_PULSE_DUR_S}

        for row, (label, (base_key, step_key)) in enumerate(params.items(), start=1):
            layout.addWidget(QLabel(label), row, 0)

            for col, key in enumerate((base_key, step_key), start=1):
                spin = QDoubleSpinBox()
                default = defaults.get(key, 0.0)
                if key.endswith("_s"):
                    scale = _display_scale(key)
                    maximum = DOUBLE_SPIN_MAX_S * scale
                    # Only the per-stimulus time increments may be negative.
                    minimum = -maximum if key == step_key else 0.0
                    double_spin_helper(
                        spin, default * scale, minimum, maximum, DOUBLE_SPIN_STEP_S * scale,
                        decimals=3,
                    )
                    # Wait for the complete typed value before snapping to the sample grid.
                    spin.setKeyboardTracking(False)
                    spin.valueChanged.connect(partial(self._time_edited, key))
                else:
                    double_spin_helper(
                        spin, default, -NI_DAQ_MAX_OUTPUT_V, NI_DAQ_MAX_OUTPUT_V, DOUBLE_SPIN_STEP_V
                    )

                    spin.valueChanged.connect(self.segmentChanged)

                layout.addWidget(spin, row, col)
                self.spinboxes[key] = spin

        self.monophasic_checkbox = QCheckBox("Monophasic")
        self.monophasic_checkbox.toggled.connect(self._phase_changed)

        layout.addWidget(self.monophasic_checkbox, 4, 0, 1, 3)

    def _snap_time_ms(self, field: str, value: float) -> float:
        """Snap edits to the sample grid independently of the arrow increment."""
        period = SAMPLE_PERIOD_MS

        # Both phases must retain equal sample counts after each stimulus increment.
        if field in ("dur_s", "step_dur_s") and not self.monophasic_checkbox.isChecked():
            period *= 2

        return round(value / period) * period

    def _time_edited(self, field: str, value: float) -> None:
        spin = self.spinboxes[field]
        with Blocker(spin):
            spin.setValue(self._snap_time_ms(field, value))
        self.segmentChanged.emit()

    def _phase_changed(self) -> None:
        for field in ("dur_s", "step_dur_s"):
            spin = self.spinboxes[field]
            with Blocker(spin):
                spin.setValue(self._snap_time_ms(field, spin.value()))
        self.segmentChanged.emit()

    def to_pulse(self) -> Pulse:
        """Read a pulse at the same precision used for editable parameters."""
        values = {
            field: round(spin.value() / _display_scale(field), DOUBLE_SPIN_PARSE_ROUND_DECIMALS)
            for field, spin in self.spinboxes.items()
        }
        return Pulse(**values, is_monophasic=self.monophasic_checkbox.isChecked())

    def set_pulse(self, pulse: Pulse) -> None:
        """Restore the editor without publishing the model's values as new edits."""
        with Blocker(self.monophasic_checkbox, *self.spinboxes.values()):
            for field, spin in self.spinboxes.items():
                spin.setValue(getattr(pulse, field) * _display_scale(field))
            self.monophasic_checkbox.setChecked(pulse.is_monophasic)

    def update_fields(self, **values: float) -> None:
        """Let the spinboxes clamp and round a drag before publishing one edit."""
        for field, value in values.items():
            spin = self.spinboxes[field]
            displayed = value * _display_scale(field)
            if field.endswith("_s"):
                displayed = self._snap_time_ms(field, displayed)
            with Blocker(spin):
                spin.setValue(displayed)
        self.segmentChanged.emit()
