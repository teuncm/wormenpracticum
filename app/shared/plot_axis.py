"""Shared axis spacing for plot widgets."""

import pyqtgraph as pg
from PySide6.QtCore import QEvent
from PySide6.QtGui import QFontMetrics


class PlotAxis(pg.AxisItem):
    """Keep the plot area fixed while placing the title close to its ticks."""

    def __init__(
        self, orientation: str, *, tick_rows: int = 1, show_axis_line: bool = True
    ) -> None:
        self._tick_rows = tick_rows
        self._show_axis_line = show_axis_line
        super().__init__(orientation)
        self.setStyle(autoExpandTextSpace=False, tickTextOffset=3)
        if orientation == "left" and self.label is not None:
            self.label.document().setDocumentMargin(2)
        self._update_tick_space()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._update_tick_space()

    def resizeEvent(self, ev=None) -> None:
        """Anchor the voltage label to the gutter when the SI prefix changes."""
        super().resizeEvent(ev)
        if self.orientation == "left" and self.label is not None:
            self.label.setX(-self.label.document().documentMargin())

    def _update_tick_space(self) -> None:
        font = self.font()
        metrics = QFontMetrics(font)
        self.setStyle(
            tickFont=font,
            tickTextWidth=metrics.horizontalAdvance("-999"),
            tickTextHeight=self._tick_rows * metrics.lineSpacing(),
        )

    def drawPicture(self, p, axisSpec, tickSpecs, textSpecs):
        if not self._show_axis_line:
            _, start, end = axisSpec
            axisSpec = (pg.mkPen(None), start, end)

        label = self.label
        if (
            self.orientation != "left"
            or label is None
            or not label.isVisible()
            or not textSpecs
        ):
            super().drawPicture(p, axisSpec, tickSpecs, textSpecs)
            return

        tick_left = min(rect.left() for rect, _, _ in textSpecs)
        min_tick_left = label.x() + label.boundingRect().height()

        if tick_left >= min_tick_left:
            super().drawPicture(p, axisSpec, tickSpecs, textSpecs)
            return

        # A precise value can outgrow the gutter at deep zoom. Fit the text
        # horizontally so that we can keep all its digits and the same plot width.
        super().drawPicture(p, axisSpec, tickSpecs, [])
        for rect, flags, text in textSpecs:
            if rect.left() >= min_tick_left:
                p.drawText(rect, int(flags), text)
                continue

            right = rect.right()
            p.save()
            p.translate(right, 0)
            p.scale((right - min_tick_left) / rect.width(), 1)
            p.drawText(rect.translated(-right, 0), int(flags), text)
            p.restore()
