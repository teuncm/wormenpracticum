"""Logarithmic zoom sliders for plot frames."""

from math import log10

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QLabel, QSlider, QVBoxLayout, QWidget

from app.shared.constants import ANALYSIS_MAX_ZOOM, ZOOM_STEPS_PER_DECADE


class LogarithmicZoomControl(QWidget):
    """Display a positive zoom factor on a logarithmic vertical slider."""

    zoomChanged = Signal(float)

    def __init__(
        self, minimum: float = 1, maximum: float = ANALYSIS_MAX_ZOOM, *, start_at_maximum: bool = False
    ) -> None:
        super().__init__()
        self._minimum = minimum
        self._decades = log10(maximum / minimum)

        self.setContentsMargins(4, 4, 0, 4)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel(f"{maximum:g}×"), alignment=Qt.AlignmentFlag.AlignHCenter)

        self.slider = QSlider(Qt.Orientation.Vertical)
        self.slider.setAccessibleName("Vertical zoom")
        steps = max(1, round(self._decades * ZOOM_STEPS_PER_DECADE))
        self.slider.setRange(0, steps)
        self.slider.setValue(self.slider.maximum() if start_at_maximum else 0)
        self.slider.setPageStep(10)
        self.slider.setTickInterval(ZOOM_STEPS_PER_DECADE)
        self.slider.setTickPosition(QSlider.TickPosition.TicksBothSides)
        layout.addWidget(self.slider, 1, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(QLabel(f"{minimum:g}×"), alignment=Qt.AlignmentFlag.AlignHCenter)
        self.slider.valueChanged.connect(self._zoom_changed)

    def sizeHint(self) -> QSize:
        """Reserve the same width for the stimulus and analysis zoom ranges."""
        size = super().sizeHint()
        metrics = self.fontMetrics()
        labels = ("0.01×", f"{ANALYSIS_MAX_ZOOM}×")
        label_width = max(metrics.horizontalAdvance(text) for text in labels)
        margins = self.contentsMargins()
        size.setWidth(max(size.width(), label_width + margins.left() + margins.right()))
        return size

    @property
    def factor(self) -> float:
        """Return the zoom factor at the current slider position."""
        exponent = self.slider.value() * self._decades / self.slider.maximum()
        return self._minimum * 10**exponent

    def _zoom_changed(self, _value: int) -> None:
        self.zoomChanged.emit(self.factor)
