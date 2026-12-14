from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QGridLayout, QLabel, QWidget

from app.feature.nidaq.nidaq_constants import NI_DAQ_MAX_OUTPUT_V
from app.feature.stimulus.pulse import Pulse
from app.shared.constants import (
    DEFAULT_PULSE_DUR_S,
    DOUBLE_SPIN_MAX_S,
    DOUBLE_SPIN_PARSE_ROUND_DECIMALS,
    DOUBLE_SPIN_STEP_S,
    DOUBLE_SPIN_STEP_V,
)
from app.shared.view_helpers import Blocker, double_spin_helper, style_label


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
            "Start (s)": ("start_s", "step_start_s"),
            "Duration (s)": ("dur_s", "step_dur_s"),
        }

        spinbox_configs = {
            "amp_v": (
                0.5,
                -NI_DAQ_MAX_OUTPUT_V,
                NI_DAQ_MAX_OUTPUT_V,
                DOUBLE_SPIN_STEP_V,
            ),
            "start_s": (0.001, 0.0, DOUBLE_SPIN_MAX_S, DOUBLE_SPIN_STEP_S),
            "dur_s": (DEFAULT_PULSE_DUR_S, 0.0, DOUBLE_SPIN_MAX_S, DOUBLE_SPIN_STEP_S),
            "step_amp_v": (
                0.0,
                -NI_DAQ_MAX_OUTPUT_V,
                NI_DAQ_MAX_OUTPUT_V,
                DOUBLE_SPIN_STEP_V,
            ),
            "step_start_s": (
                0.0,
                -DOUBLE_SPIN_MAX_S,
                DOUBLE_SPIN_MAX_S,
                DOUBLE_SPIN_STEP_S,
            ),
            "step_dur_s": (
                0.0,
                -DOUBLE_SPIN_MAX_S,
                DOUBLE_SPIN_MAX_S,
                DOUBLE_SPIN_STEP_S,
            ),
        }

        for row, (label, (base_key, step_key)) in enumerate(params.items(), start=1):
            layout.addWidget(QLabel(label), row, 0)

            for col, key in enumerate([base_key, step_key], start=1):
                default_val, min_val, max_val, step = spinbox_configs[key]

                spin = QDoubleSpinBox()
                double_spin_helper(spin, default_val, min_val, max_val, step)

                spin.valueChanged.connect(self.segmentChanged)

                layout.addWidget(spin, row, col)
                self.spinboxes[key] = spin

        self.monophasic_checkbox = QCheckBox("Monophasic")
        self.monophasic_checkbox.stateChanged.connect(self.segmentChanged)

        layout.addWidget(self.monophasic_checkbox, 4, 0, 1, 3)

    def to_pulse(self) -> Pulse:
        """Read a pulse at the same precision used for editable parameters."""
        values = {
            field: round(spin.value(), DOUBLE_SPIN_PARSE_ROUND_DECIMALS)
            for field, spin in self.spinboxes.items()
        }
        return Pulse(**values, is_monophasic=self.monophasic_checkbox.isChecked())

    def set_pulse(self, pulse: Pulse) -> None:
        """Restore the editor without publishing the model's values as new edits."""
        with Blocker(self):
            for field, spin in self.spinboxes.items():
                spin.setValue(getattr(pulse, field))
            self.monophasic_checkbox.setChecked(pulse.is_monophasic)

    def update_fields(self, **values: float) -> None:
        """Let the spinboxes clamp and round a drag before publishing one edit."""
        with Blocker(self):
            for field, value in values.items():
                self.spinboxes[field].setValue(value)
        self.segmentChanged.emit()
