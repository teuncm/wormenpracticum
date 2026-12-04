"""Apply the plot palette to open plots and to plots created later."""

import pyqtgraph as pg
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget

from app.shared.trace_rendering import RecordingTrace


class ThemedPlotWidget(pg.PlotWidget):
    """Keep plot colors in sync with the current preference."""

    colors_changed = Signal()

    def apply_palette(self) -> None:
        """Recolor existing plot objects without rebuilding the viewport."""
        self.setBackground(pg.getConfigOption("background"))
        color = pg.mkColor(pg.getConfigOption("foreground"))
        plot = self.getPlotItem()
        if plot is None:
            return

        for side in ("left", "bottom", "right", "top"):
            axis = plot.getAxis(side)
            axis.setPen(color)
            axis.setTextPen(color)
        plot.titleLabel.setText(plot.titleLabel.text, color=color.name())

        for item in plot.items:
            if isinstance(item, RecordingTrace):
                item.set_trace_color(color)
            elif isinstance(item, pg.TextItem):
                item.setColor(color)

        self.colors_changed.emit()


def set_plot_theme(dark: bool, *, root: QWidget | None = None) -> None:
    """Set defaults for new plots and update any plots under the supplied root."""
    pg.setConfigOptions(background="k" if dark else "w", foreground="d" if dark else "k")
    if root is not None:
        for plot in root.findChildren(ThemedPlotWidget):
            plot.apply_palette()
