from math import floor

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from app.feature.filter.filter_config import (
    DEFAULT_GAUSSIAN_SIGMA_MS,
    FilterConfig,
    SmoothingMethod,
)
from app.shared.view_helpers import Blocker


class _FilterMenu(QMenu):
    """Open above the Filtering button when the sidebar has room."""

    def showEvent(self, event) -> None:
        super().showEvent(event)
        button = self.parentWidget()
        if button is None:
            return

        screen = button.screen().availableGeometry()
        origin = button.mapToGlobal(button.rect().topLeft())
        top = origin.y() - self.height()
        if top >= screen.top():
            left = max(screen.left(), min(origin.x(), screen.right() - self.width() + 1))
            self.move(left, top)


class FilterControls(QWidget):
    """Edit the shared recording filters inline or from a dropdown."""

    settings_changed = Signal()
    apply_requested = Signal()
    auto_update_changed = Signal(bool)
    _cutoff_steps = 300
    _gaussian_steps_per_ms = 1000
    _gaussian_slider_max_ms = 2.0

    def __init__(self, *, dropdown: bool = False):
        super().__init__()

        self._recording_available = False
        self._slider_limit_hz = 0.0

        self.smoothing_enabled = QCheckBox("Enable smoothing")
        self.smoothing_type = QComboBox()
        self.smoothing_type.addItems(("Butterworth low-pass", "Gaussian smoothing"))

        self.cutoff = QDoubleSpinBox()
        self.cutoff.setRange(0.01, 100_000)
        self.cutoff.setSuffix(" Hz")

        self.cutoff_slider = QSlider(Qt.Orientation.Horizontal)
        self.cutoff_slider.setAccessibleName("Low-pass cutoff")
        self.cutoff_slider.setRange(0, self._cutoff_steps)

        self.gaussian_sigma = QDoubleSpinBox()
        self.gaussian_sigma.setDecimals(3)
        self.gaussian_sigma.setRange(0.001, 100.0)
        self.gaussian_sigma.setSingleStep(0.001)
        self.gaussian_sigma.setSuffix(" ms")
        self.gaussian_sigma.setValue(DEFAULT_GAUSSIAN_SIGMA_MS)

        self.gaussian_slider = QSlider(Qt.Orientation.Horizontal)
        self.gaussian_slider.setAccessibleName("Gaussian standard deviation")
        self.gaussian_slider.setRange(
            1, round(self._gaussian_slider_max_ms * self._gaussian_steps_per_ms)
        )
        self.gaussian_slider.setPageStep(25)
        self.gaussian_slider.setValue(
            round(DEFAULT_GAUSSIAN_SIGMA_MS * self._gaussian_steps_per_ms)
        )

        self.suppress_50hz = QCheckBox("Suppress 50 Hz interference")
        self.remove_dc = QCheckBox("Remove DC offset")

        self.auto_update = QCheckBox("Auto update")
        self.auto_update.setChecked(True)
        self.auto_update.setToolTip("Update the plot while dragging the cutoff slider.")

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

        self.apply_button = QPushButton("Apply settings")
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self.apply_requested.emit)

        form = QWidget()
        settings = QFormLayout(form)
        settings.setContentsMargins(0, 0, 0, 0)
        settings.addRow(self.smoothing_enabled)
        settings.addRow("Filter type", self.smoothing_type)

        # Keep the panels in the same order as the method selector.
        self._smoothing_parameters = QStackedWidget()
        for label, field, slider in (
            ("Low-pass cutoff", self.cutoff, self.cutoff_slider),
            ("Standard deviation", self.gaussian_sigma, self.gaussian_slider),
        ):
            panel = QWidget()
            parameters = QFormLayout(panel)
            parameters.setContentsMargins(0, 0, 0, 0)
            parameters.addRow(label, field)
            parameters.addRow(slider)
            self._smoothing_parameters.addWidget(panel)
        settings.addRow(self._smoothing_parameters)
        settings.addRow(self.suppress_50hz)
        settings.addRow(self.remove_dc)
        settings.addRow(self.auto_update)

        # QFormLayout redistributes its rows when a child is hidden. Keep one
        # visible footer row so its controls can change without moving the form.
        footer = QWidget()
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(0, 0, 0, 0)
        footer_layout.addWidget(self.apply_button)
        footer_layout.addWidget(self.status)
        settings.addRow(footer)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        if dropdown:
            settings.setContentsMargins(8, 8, 8, 8)
            toggle = QToolButton()
            toggle.setText("Filtering")
            toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            toggle.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = _FilterMenu(toggle)
            action = QWidgetAction(menu)
            action.setDefaultWidget(form)
            menu.addAction(action)
            toggle.setMenu(menu)
            layout.addWidget(toggle, alignment=Qt.AlignmentFlag.AlignLeft)
        else:
            layout.addWidget(form)

        self.auto_update.toggled.connect(self.auto_update_changed.emit)
        self.smoothing_enabled.toggled.connect(self._smoothing_changed)
        self.smoothing_type.currentIndexChanged.connect(self._smoothing_changed)
        self.cutoff_slider.valueChanged.connect(self._cutoff_dragged)
        self.cutoff.valueChanged.connect(self._cutoff_changed)
        self.gaussian_slider.valueChanged.connect(self._gaussian_dragged)
        self.gaussian_sigma.valueChanged.connect(self._gaussian_sigma_changed)
        self.suppress_50hz.toggled.connect(
            lambda _checked: self.settings_changed.emit()
        )
        self.remove_dc.toggled.connect(lambda _checked: self.settings_changed.emit())

    def set_config(
        self,
        config: FilterConfig,
        *,
        inactive_cutoff: float = 0.0,
        inactive_gaussian_sigma: float = DEFAULT_GAUSSIAN_SIGMA_MS,
        inactive_method: SmoothingMethod = SmoothingMethod.BUTTERWORTH,
    ) -> None:
        # Loading saved settings must not schedule a new filter pass.
        with Blocker(
            self.smoothing_enabled,
            self.smoothing_type,
            self.cutoff,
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
            self.gaussian_sigma.setValue(
                config.gaussian_sigma_ms or inactive_gaussian_sigma
            )
            self.suppress_50hz.setChecked(config.suppress_50hz)
            self.remove_dc.setChecked(config.remove_dc_offset)

        self._update_smoothing_controls()
        self._sync_cutoff_slider()
        self._sync_gaussian_slider()

    def set_sample_rate(self, rate: float | None) -> None:
        # Round down so the rightmost position stays below Nyquist.
        maximum = min(self.cutoff.maximum(), rate * 0.499) if rate else 0.0
        self._slider_limit_hz = floor(maximum * 100) / 100
        self._update_smoothing_controls()
        self._sync_cutoff_slider()

        # At slow sample rates, let the slider reach a standard deviation of one sample.
        gaussian_max_ms = max(self._gaussian_slider_max_ms, 1000 / rate if rate else 0)
        gaussian_max_ms = min(gaussian_max_ms, self.gaussian_sigma.maximum())
        with Blocker(self.gaussian_slider):
            self.gaussian_slider.setMaximum(
                round(gaussian_max_ms * self._gaussian_steps_per_ms)
            )
        self._sync_gaussian_slider()

    def set_auto_update(self, enabled: bool) -> None:
        """Choose whether dragging and typing apply continuously or on commit."""
        with Blocker(self.auto_update):
            self.auto_update.setChecked(enabled)

        self.cutoff_slider.setTracking(enabled)
        self.cutoff.setKeyboardTracking(enabled)
        self.gaussian_slider.setTracking(enabled)
        self.gaussian_sigma.setKeyboardTracking(enabled)

    def set_recording_available(
        self, available: bool, sample_rate: float | None
    ) -> None:
        """Enable editing when there are voltage channels to filter."""
        self._recording_available = available
        self.set_sample_rate(sample_rate if available else None)

        for control in (
            self.smoothing_enabled,
            self.smoothing_type,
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
        """Enable Apply for unapplied settings when Auto update is off."""
        identity = FilterConfig(0, False, False)
        pending = self._recording_available and self.to_config() != (
            applied or identity
        )
        self.apply_button.setEnabled(pending and not self.auto_update.isChecked())

    @property
    def selected_method(self) -> SmoothingMethod:
        return SmoothingMethod(self.smoothing_type.currentIndex())

    def _update_smoothing_controls(self) -> None:
        method = self.selected_method
        self._smoothing_parameters.setCurrentIndex(method)

        enabled = self._recording_available and self.smoothing_enabled.isChecked()
        butterworth = enabled and method == SmoothingMethod.BUTTERWORTH
        gaussian = enabled and method == SmoothingMethod.GAUSSIAN

        self.cutoff.setEnabled(butterworth)
        self.cutoff_slider.setEnabled(
            butterworth and self._slider_limit_hz > self.cutoff.minimum()
        )
        self.gaussian_sigma.setEnabled(gaussian)
        self.gaussian_slider.setEnabled(gaussian)

    def _smoothing_changed(self, _value: bool | int) -> None:
        if (
            self.smoothing_enabled.isChecked()
            and self.selected_method == SmoothingMethod.BUTTERWORTH
            and self.cutoff.minimum() <= self._slider_limit_hz < self.cutoff.value()
        ):
            # A remembered cutoff may be outside the range of a new recording.
            with Blocker(self.cutoff):
                self.cutoff.setValue(self._slider_limit_hz)
            self._sync_cutoff_slider()

        self._update_smoothing_controls()
        self.settings_changed.emit()

    def _gaussian_dragged(self, position: int) -> None:
        self.gaussian_sigma.setValue(position / self._gaussian_steps_per_ms)

    def _gaussian_sigma_changed(self, _value: float) -> None:
        self._sync_gaussian_slider()
        self.settings_changed.emit()

    def _sync_gaussian_slider(self) -> None:
        with Blocker(self.gaussian_slider):
            self.gaussian_slider.setValue(
                round(self.gaussian_sigma.value() * self._gaussian_steps_per_ms)
            )

    def _cutoff_dragged(self, position: int) -> None:
        minimum = self.cutoff.minimum()
        if self._slider_limit_hz <= minimum:
            return
        # Bypassing the filter is handled by the checkbox, even at the left edge.
        cutoff = (
            minimum + (self._slider_limit_hz - minimum) * position / self._cutoff_steps
        )

        # The spin box rounds the cutoff; don't snap the pointer back to that rounded value.
        with Blocker(self.cutoff_slider):
            self.cutoff.setValue(cutoff)

    def _cutoff_changed(self, _value: float) -> None:
        if not self.cutoff_slider.signalsBlocked():
            self._sync_cutoff_slider()
        self.settings_changed.emit()

    def _sync_cutoff_slider(self) -> None:
        minimum = self.cutoff.minimum()
        position = 0
        if self._slider_limit_hz > minimum:
            fraction = (self.cutoff.value() - minimum) / (
                self._slider_limit_hz - minimum
            )
            position = round(self._cutoff_steps * min(1.0, fraction))

        with Blocker(self.cutoff_slider):
            self.cutoff_slider.setValue(position)

    def to_config(self) -> FilterConfig:
        method = self.selected_method if self.smoothing_enabled.isChecked() else None
        return FilterConfig(
            self.cutoff.value() if method == SmoothingMethod.BUTTERWORTH else 0.0,
            self.suppress_50hz.isChecked(),
            self.remove_dc.isChecked(),
            gaussian_sigma_ms=self.gaussian_sigma.value()
            if method == SmoothingMethod.GAUSSIAN
            else 0.0,
        )
