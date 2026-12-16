from dataclasses import replace
from math import floor, log10

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.feature.filter.filter_config import (
    DEFAULT_GAUSSIAN_SIGMA_MS,
    DEFAULT_HIGH_PASS_CUTOFF_HZ,
    FilterConfig,
    SmoothingMethod,
)
from app.shared.view_helpers import Blocker


class _CutoffControl(QWidget):
    """Keep a Butterworth cutoff field and its linear slider in sync."""

    def __init__(self, label: str):
        super().__init__()
        self._limit_hz = 0.0
        self.field = QDoubleSpinBox()
        self.field.setRange(0.01, 100_000)
        self.field.setSuffix(" Hz")

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setAccessibleName(label)
        self.slider.setRange(0, 300)

        layout = QFormLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addRow(label, self.field)
        layout.addRow(self.slider)
        self.slider.valueChanged.connect(self._dragged)
        self.field.valueChanged.connect(self.sync_slider)

    def set_sample_rate(self, rate: float | None) -> None:
        # Keep the slider below Nyquist even after rounding to the field precision.
        maximum = min(self.field.maximum(), rate * 0.499) if rate else 0.0
        self._limit_hz = floor(maximum * 100) / 100
        self.slider.setEnabled(self._limit_hz > self.field.minimum())
        self.sync_slider()

    def clamp_to_recording(self) -> None:
        """A remembered cutoff may exceed the new recording's available bandwidth."""
        if self.field.minimum() <= self._limit_hz < self.field.value():
            with Blocker(self.field):
                self.field.setValue(self._limit_hz)
            self.sync_slider()

    def _dragged(self, position: int) -> None:
        minimum = self.field.minimum()
        if self._limit_hz <= minimum:
            return

        fraction = position / self.slider.maximum()
        # Spinbox rounding should never move the slider under the pointer.
        with Blocker(self.slider):
            self.field.setValue(minimum + (self._limit_hz - minimum) * fraction)

    def sync_slider(self) -> None:
        if self.slider.signalsBlocked():
            return

        minimum = self.field.minimum()
        fraction = 0.0
        if self._limit_hz > minimum:
            fraction = (self.field.value() - minimum) / (self._limit_hz - minimum)
        with Blocker(self.slider):
            self.slider.setValue(round(self.slider.maximum() * min(1.0, fraction)))


class FilterControls(QWidget):
    """Edit the shared recording filters."""

    # Temporarily offer only Gaussian smoothing in the filter window.
    show_frequency_filters = False

    settings_changed = Signal()
    apply_requested = Signal()
    auto_apply_changed = Signal(bool)
    _gaussian_steps_per_decade = 100

    def __init__(self):
        super().__init__()

        self._recording_available = False
        self._sample_rate_hz: float | None = None

        self.smoothing_enabled = QCheckBox("Enable smoothing")
        self.smoothing_type = QComboBox()
        self.smoothing_type.addItems(("Butterworth low-pass", "Gaussian smoothing"))

        self._low_pass = _CutoffControl("Low-pass cutoff")
        self.cutoff = self._low_pass.field
        self.cutoff_slider = self._low_pass.slider

        self.high_pass_enabled = QCheckBox("Enable Butterworth high-pass")
        self._high_pass = _CutoffControl("High-pass cutoff")
        self.high_pass_cutoff = self._high_pass.field
        self.high_pass_cutoff.setValue(DEFAULT_HIGH_PASS_CUTOFF_HZ)
        self.high_pass_slider = self._high_pass.slider

        self.gaussian_sigma = QDoubleSpinBox()
        # Keep adjacent slider positions distinct even near 0.001 ms.
        self.gaussian_sigma.setDecimals(5)
        self.gaussian_sigma.setRange(0.001, 100.0)
        self.gaussian_sigma.setSingleStep(0.001)
        self.gaussian_sigma.setSuffix(" ms")
        self.gaussian_sigma.setValue(DEFAULT_GAUSSIAN_SIGMA_MS)

        self.gaussian_slider = QSlider(Qt.Orientation.Horizontal)
        self.gaussian_slider.setAccessibleName("Gaussian standard deviation")
        # Four equal spans cover 0.001, 0.01, 0.1, 1 and 10 ms at every sample rate.
        self.gaussian_slider.setRange(0, 4 * self._gaussian_steps_per_decade)
        self.gaussian_slider.setPageStep(10)
        self.samples_per_sigma = QLabel()
        self._sync_gaussian_slider()

        self.suppress_50hz = QCheckBox("Suppress 50 Hz interference")
        self.invert_polarity = QCheckBox("Invert polarity")
        self.invert_polarity.setToolTip(
            "Reverse the voltage sign on every pin for the entire recording."
        )
        self.remove_dc = QCheckBox("Median correction")
        self.remove_dc.setToolTip("Subtract the median voltage from each channel.")

        self.auto_apply = QCheckBox("Auto")
        self.auto_apply.setChecked(True)
        self.auto_apply.setToolTip("Apply filter settings automatically while editing.")

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        status_policy = QSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        status_policy.setRetainSizeWhenHidden(True)
        self.status.setSizePolicy(status_policy)
        self.status.setFixedHeight(2 * self.status.fontMetrics().lineSpacing())
        self.status.hide()

        self.apply_button = QPushButton("Apply")
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self.apply_requested.emit)

        settings = QFormLayout(self)
        settings.setContentsMargins(0, 0, 0, 0)
        settings.addRow(self.smoothing_enabled)
        settings.addRow("Filter type", self.smoothing_type)

        # Keep the panels in the same order as the method selector.
        self._smoothing_parameters = QStackedWidget()
        self._smoothing_parameters.addWidget(self._low_pass)
        gaussian_panel = QWidget()
        parameters = QFormLayout(gaussian_panel)
        parameters.setContentsMargins(0, 0, 0, 0)
        parameters.addRow("Standard deviation", self.gaussian_sigma)
        parameters.addRow(self.gaussian_slider)
        parameters.addRow("Samples per σ", self.samples_per_sigma)
        self._smoothing_parameters.addWidget(gaussian_panel)
        settings.addRow(self._smoothing_parameters)

        settings.addRow(self.high_pass_enabled)
        settings.addRow(self._high_pass)
        settings.addRow(self.suppress_50hz)

        if not self.show_frequency_filters:
            self.smoothing_enabled.setText("Enable Gaussian smoothing")
            self.smoothing_type.setCurrentIndex(SmoothingMethod.GAUSSIAN)
            for control in (
                self.smoothing_type,
                self.high_pass_enabled,
                self._high_pass,
                self.suppress_50hz,
            ):
                settings.setRowVisible(control, False)

        self._update_filter_controls()
        settings.addRow(self.remove_dc)
        settings.addRow(self.invert_polarity)

        actions = QHBoxLayout()
        actions.addWidget(self.apply_button, 1)
        actions.addWidget(self.auto_apply)

        # QFormLayout redistributes its rows when a child is hidden. Keep one
        # visible footer row so its controls can change without moving the form.
        footer = QWidget()
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(0, 0, 0, 0)
        footer_layout.addLayout(actions)
        footer_layout.addWidget(self.status)
        settings.addRow(footer)

        self.auto_apply.toggled.connect(self.auto_apply_changed.emit)
        self.smoothing_enabled.toggled.connect(self._smoothing_changed)
        self.smoothing_type.currentIndexChanged.connect(self._smoothing_changed)
        self.high_pass_enabled.toggled.connect(self._high_pass_changed)
        self.cutoff.valueChanged.connect(self.settings_changed)
        self.high_pass_cutoff.valueChanged.connect(self.settings_changed)
        self.gaussian_slider.valueChanged.connect(self._gaussian_dragged)
        self.gaussian_sigma.valueChanged.connect(self._gaussian_sigma_changed)
        for checkbox in (self.suppress_50hz, self.remove_dc, self.invert_polarity):
            checkbox.toggled.connect(self.settings_changed)

    def set_config(
        self,
        config: FilterConfig,
        *,
        inactive_cutoff: float = 0.0,
        inactive_high_pass: float = DEFAULT_HIGH_PASS_CUTOFF_HZ,
        inactive_gaussian_sigma: float = DEFAULT_GAUSSIAN_SIGMA_MS,
        inactive_method: SmoothingMethod = SmoothingMethod.BUTTERWORTH,
    ) -> None:
        # Preserve legacy presets in the model, but never apply invisible stages
        # when the user submits a new draft from the simplified editor.
        if not self.show_frequency_filters:
            inactive_method = SmoothingMethod.GAUSSIAN
            config = replace(
                config, low_pass_cutoff_hz=0, high_pass_cutoff_hz=0, suppress_50hz=False
            )

        # Loading saved settings must not schedule a new filter pass.
        with Blocker(
            self.smoothing_enabled,
            self.high_pass_enabled,
            self.invert_polarity,
            self.smoothing_type,
            self.cutoff,
            self.high_pass_cutoff,
            self.gaussian_sigma,
            self.suppress_50hz,
            self.remove_dc,
        ):
            method = config.smoothing_method
            self.smoothing_enabled.setChecked(method is not None)
            self.smoothing_type.setCurrentIndex(
                method if method is not None else inactive_method
            )
            self.cutoff.setValue(config.low_pass_cutoff_hz or inactive_cutoff)
            self.high_pass_enabled.setChecked(bool(config.high_pass_cutoff_hz))
            self.high_pass_cutoff.setValue(
                config.high_pass_cutoff_hz or inactive_high_pass
            )
            self.invert_polarity.setChecked(config.invert_polarity)
            self.gaussian_sigma.setValue(
                config.gaussian_sigma_ms or inactive_gaussian_sigma
            )
            self.suppress_50hz.setChecked(config.suppress_50hz)
            self.remove_dc.setChecked(config.remove_dc_offset)

        self._update_filter_controls()
        self._low_pass.sync_slider()
        self._high_pass.sync_slider()
        self._sync_gaussian_slider()

    def set_sample_rate(self, rate: float | None) -> None:
        self._sample_rate_hz = rate
        self._update_samples_per_sigma()
        self._low_pass.set_sample_rate(rate)
        self._high_pass.set_sample_rate(rate)
        self._update_filter_controls()

    def set_auto_apply(self, enabled: bool) -> None:
        """Set automatic application while keeping sliders and spinboxes in sync."""
        with Blocker(self.auto_apply):
            self.auto_apply.setChecked(enabled)

        self.cutoff.setKeyboardTracking(enabled)
        self.high_pass_cutoff.setKeyboardTracking(enabled)
        self.gaussian_sigma.setKeyboardTracking(enabled)

    def set_recording_available(
        self, available: bool, sample_rate: float | None
    ) -> None:
        """Enable editing when there are voltage channels to filter."""
        self._recording_available = available
        self.set_sample_rate(sample_rate if available else None)

        for control in (
            self.smoothing_enabled,
            self.high_pass_enabled,
            self.invert_polarity,
            self.suppress_50hz,
            self.remove_dc,
        ):
            control.setEnabled(available)

        self.show_status(
            "" if available else "Record or load data with voltage channels."
        )

    def show_status(self, message: str) -> None:
        self.status.setFixedHeight(2 * self.status.fontMetrics().lineSpacing())
        self.status.setText(message)
        self.status.setToolTip(message)
        self.status.setVisible(bool(message))

    def show_applied_config(self, applied: FilterConfig | None) -> None:
        """Enable Apply for unapplied settings when Auto is off."""
        identity = FilterConfig(0, False, False)
        pending = self._recording_available and self.to_config() != (
            applied or identity
        )
        self.apply_button.setEnabled(pending and not self.auto_apply.isChecked())

    @property
    def selected_method(self) -> SmoothingMethod:
        return SmoothingMethod(self.smoothing_type.currentIndex())

    def _update_filter_controls(self) -> None:
        method = self.selected_method
        self._smoothing_parameters.setCurrentIndex(method)

        enabled = self._recording_available and self.smoothing_enabled.isChecked()
        butterworth = enabled and method == SmoothingMethod.BUTTERWORTH

        self.smoothing_type.setEnabled(enabled)
        # Disable the entire panel so the form label follows its spinbox and slider.
        self._smoothing_parameters.setEnabled(enabled)
        self._low_pass.setEnabled(butterworth)
        self._high_pass.setEnabled(
            self._recording_available and self.high_pass_enabled.isChecked()
        )

    def _smoothing_changed(self, _value: bool | int) -> None:
        if (
            self.smoothing_enabled.isChecked()
            and self.selected_method == SmoothingMethod.BUTTERWORTH
        ):
            self._low_pass.clamp_to_recording()
        self._update_filter_controls()
        self.settings_changed.emit()

    def _high_pass_changed(self, enabled: bool) -> None:
        if enabled:
            self._high_pass.clamp_to_recording()
        self._update_filter_controls()
        self.settings_changed.emit()

    def _gaussian_dragged(self, position: int) -> None:
        decades = position / self._gaussian_steps_per_decade
        self.gaussian_sigma.setValue(self.gaussian_sigma.minimum() * 10**decades)

    def _gaussian_sigma_changed(self, _value: float) -> None:
        self._sync_gaussian_slider()
        self.settings_changed.emit()

    def _sync_gaussian_slider(self) -> None:
        # Larger typed or saved values remain valid. Qt caps the handle at 10 ms.
        decades = log10(self.gaussian_sigma.value() / self.gaussian_sigma.minimum())
        with Blocker(self.gaussian_slider):
            self.gaussian_slider.setValue(round(decades * self._gaussian_steps_per_decade))
        self._update_samples_per_sigma()

    def _update_samples_per_sigma(self) -> None:
        """Show the draft width in samples even when Auto is off."""
        if not self._sample_rate_hz:
            self.samples_per_sigma.setText("—")
            return

        samples = self.gaussian_sigma.value() * self._sample_rate_hz / 1000
        self.samples_per_sigma.setText(f"{samples:.5g}")

    def to_config(self) -> FilterConfig:
        method = self.selected_method if self.smoothing_enabled.isChecked() else None
        return FilterConfig(
            low_pass_cutoff_hz=self.cutoff.value()
            if method == SmoothingMethod.BUTTERWORTH
            else 0.0,
            high_pass_cutoff_hz=self.high_pass_cutoff.value()
            if self.high_pass_enabled.isChecked()
            else 0.0,
            invert_polarity=self.invert_polarity.isChecked(),
            suppress_50hz=self.suppress_50hz.isChecked(),
            remove_dc_offset=self.remove_dc.isChecked(),
            gaussian_sigma_ms=self.gaussian_sigma.value()
            if method == SmoothingMethod.GAUSSIAN
            else 0.0,
        )
