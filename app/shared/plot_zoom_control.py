"""Logarithmic zoom sliders for plot frames."""

import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QLabel, QSlider, QVBoxLayout, QWidget


class LogarithmicZoomControl(QWidget):
    """Display a positive zoom factor on a logarithmic vertical slider."""

    zoomChanged = Signal(float)

    def __init__(
        self, minimum: float, maximum: float, *, start_at_maximum: bool = False
    ) -> None:
        super().__init__()
        self._minimum = minimum
        self._maximum = maximum

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 0, 4)
        layout.addWidget(QLabel(f"{maximum:g}×"), alignment=Qt.AlignmentFlag.AlignHCenter)

        self.slider = QSlider(Qt.Orientation.Vertical)
        self.slider.setAccessibleName("Vertical zoom")
        self.slider.setRange(0, 200)
        self.slider.setValue(self.slider.maximum() if start_at_maximum else 0)
        self.slider.setPageStep(10)
        self.slider.setTickInterval(100)
        self.slider.setTickPosition(QSlider.TickPosition.TicksBothSides)
        layout.addWidget(self.slider, 1, Qt.AlignmentFlag.AlignRight)
        layout.addWidget(QLabel(f"{minimum:g}×"), alignment=Qt.AlignmentFlag.AlignHCenter)
        self.slider.valueChanged.connect(self._zoom_changed)

    @property
    def factor(self) -> float:
        """Return the zoom factor at the current slider position."""
        position = self.slider.value() / self.slider.maximum()
        return self._minimum * (self._maximum / self._minimum) ** position

    def _zoom_changed(self, _value: int) -> None:
        self.zoomChanged.emit(self.factor)

    def match_plot_palette(self, plot: pg.PlotWidget) -> None:
        """Match the plot canvas while keeping the native slider style."""
        background = plot.backgroundBrush()
        if background.style() == Qt.BrushStyle.NoBrush:
            return

        palette = self.palette()
        palette.setBrush(QPalette.ColorRole.Window, background)
        palette.setColor(
            QPalette.ColorRole.WindowText, plot.getAxis("left").textPen().color()
        )
        self.setPalette(palette)
        self.setAutoFillBackground(True)
