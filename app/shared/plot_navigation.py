"""Horizontal navigation within the fitted time or data range of a plot."""

import pyqtgraph as pg
from PySide6.QtCore import Qt


def limit_sample_zoom(
    view_box: pg.ViewBox, rate: float | None, *, duration_s: float | None = None
) -> None:
    """Keep the viewport at least twenty sample periods wide when possible."""
    span = 20 / rate if rate is not None else None
    if span is not None and duration_s is not None:
        span = min(span, duration_s)
    view_box.setLimits(minXRange=span)


class HorizontalViewBox(pg.ViewBox):
    """Use pyqtgraph's pan and zoom with a fixed horizontal extent."""

    def __init__(self) -> None:
        super().__init__(enableMenu=False)
        self.setMouseMode(self.PanMode)
        self._full_x_range: tuple[float, float] | None = None
        self.clear_navigation()

    def zoomed_range(self) -> tuple[float, float] | None:
        """Only carry a manual zoom forward. A fitted view follows the full selection."""
        if self._full_x_range is None:
            return None
        start, end = self._full_x_range
        left, right = self.viewRange()[0]
        if right - left >= (end - start) * (1 - 1e-9):
            return None
        return left, right

    def fit_x(
        self, left: float, right: float, *, padding: float = 0,
        viewport: tuple[float, float] | None = None,
    ) -> None:
        """Update navigation limits and keep a zoomed viewport inside them."""
        margin = (right - left) * padding
        left, right = left - margin, right + margin
        self._full_x_range = (left, right)
        self.setLimits(xMin=left, xMax=right)
        if viewport is not None:
            width = min(viewport[1] - viewport[0], right - left)
            left = max(left, min(viewport[0], right - width))
            right = left + width
        self.setXRange(left, right, padding=0)
        self.setMouseEnabled(x=True, y=False)

    def fit_data(self) -> None:
        """Fit plotted data, then use that fitted X range as the navigation limits."""
        self.setLimits(xMin=float("-inf"), xMax=float("inf"))
        self.autoRange()
        left, right = self.viewRange()[0]
        self.fit_x(left, right)

    def fit_y(self) -> None:
        """Fit updated measurements without disturbing horizontal zoom or pan limits."""
        bounds = self.childrenBounds()[1]
        if bounds is not None:
            self.setYRange(*bounds)

    def clear_navigation(self) -> None:
        """Disable navigation while no data can be displayed."""
        self._full_x_range = None
        self.setMouseEnabled(x=False, y=False)

    def mouseDragEvent(self, ev, axis=None):
        # Reserve the right mouse button for the plot's save menu.
        if (
            ev.button() == Qt.MouseButton.RightButton
            or self._full_x_range is None
            or axis == self.YAxis
        ):
            ev.ignore()
            return
        super().mouseDragEvent(ev, axis)

    def keyPressEvent(self, ev):
        bounds = self._full_x_range
        if bounds is None:
            ev.ignore()
            return

        key = ev.key()
        if key == Qt.Key.Key_Backspace:
            self.setXRange(*bounds, padding=0)
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            left, right = self.viewRange()[0]
            step = 0.1 * (right - left)
            self.translateBy(x=-step if key == Qt.Key.Key_Left else step)
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus):
            self.scaleBy(x=1.25 if key == Qt.Key.Key_Minus else 0.8)
        else:
            ev.ignore()
            return
        ev.accept()
