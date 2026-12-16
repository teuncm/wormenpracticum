"""Read a recording sample without changing plot bounds."""

from collections.abc import Callable
from dataclasses import dataclass

import pyqtgraph as pg
from PySide6.QtCore import QEvent, QObject, QPointF, Qt
from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsItem

from app.shared.view_helpers import plot_scene


def format_cursor_value(value: float, unit: str) -> str:
    """Scale before rounding so the readout keeps three decimal places in any unit."""
    scale, prefix = pg.siScale(value)
    return f"{value * scale:.3f} {prefix}{unit}"


@dataclass(frozen=True)
class CursorPoint:
    x: float
    y: float
    text: str


class HoverCursor(QObject):
    """Keep the marker and readout out of the plot's data and mouse handling."""

    def __init__(
        self, plot: pg.PlotWidget, lookup: Callable[[QPointF], CursorPoint | None]
    ):
        super().__init__(plot)
        self.lookup = lookup
        self.box = plot.getViewBox()
        self.enabled = True
        self._current: CursorPoint | None = None

        pen = pg.mkPen((20, 123, 209, 160), width=1, style=Qt.PenStyle.DashLine)
        self.vertical = pg.InfiniteLine(angle=90, pen=pen)
        self.horizontal = pg.InfiniteLine(angle=0, pen=pen)
        self.marker = QGraphicsEllipseItem(-4, -4, 8, 8)
        self.marker.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        self.marker.setBrush(pg.mkBrush("#147bd1"))
        self.marker.setPen(pg.mkPen("white", width=1.5))
        self.label = pg.TextItem(color="white", fill=pg.mkBrush(30, 39, 50, 230))
        # Draw the crosshair behind the marker and readout.
        self._items = (self.vertical, self.horizontal, self.marker, self.label)
        for item in self._items:
            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            item.setZValue(100)
            item.hide()
            self.box.addItem(item, ignoreBounds=True)

        plot_scene(plot).sigMouseMoved.connect(self._move)
        plot.viewport().installEventFilter(self)
        self.box.sigRangeChanged.connect(self.hide)
        self.box.sigResized.connect(self.hide)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() in (
            QEvent.Type.Leave,
            QEvent.Type.Hide,
            QEvent.Type.MouseButtonPress,
        ):
            self.hide()
        return False

    def hide(self, *_args) -> None:
        self._current = None
        for item in self._items:
            item.hide()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        if not enabled:
            self.hide()

    def _move(self, scene_position: QPointF) -> None:
        if not self.enabled:
            return
        bounds = self.box.sceneBoundingRect()
        if not bounds.contains(scene_position):
            self.hide()
            return

        point = self.lookup(self.box.mapSceneToView(scene_position))
        if point is None:
            self.hide()
            return

        if point == self._current:
            return

        position = QPointF(point.x, point.y)
        scene = self.box.mapViewToScene(position)
        if not bounds.contains(scene):
            self.hide()
            return

        # Place the text toward the plot interior without covering the sample.
        left = scene.x() > bounds.center().x()
        above = scene.y() > bounds.center().y()
        self._current = point
        self.label.setAnchor((int(left), int(above)))
        self.label.setText(point.text)
        offset = QPointF(-9 if left else 9, -9 if above else 9)
        self.label.setPos(self.box.mapSceneToView(scene + offset))
        self.vertical.setValue(point.x)
        self.horizontal.setValue(point.y)
        self.marker.setPos(position)
        for item in self._items:
            item.show()
