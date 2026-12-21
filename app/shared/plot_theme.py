"""Apply the plot palette to open plots and to plots created later."""

import pyqtgraph as pg
from PySide6.QtCore import Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QListView, QSlider, QWidget

from app.shared.trace_rendering import RecordingTrace


def _apply_control_palette(frame: QWidget) -> None:
    """Include the empty corner between the two controls in the plot background."""
    background = pg.mkColor(pg.getConfigOption("background"))
    foreground = pg.mkColor(pg.getConfigOption("foreground"))
    palette = frame.palette()
    role = QPalette.ColorRole
    for surface in (role.Window, role.Base, role.Button):
        palette.setColor(surface, background)
    for text in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(text, foreground)

    frame.setPalette(palette)

    # Qt caches stylesheet palette references across theme changes on Windows.
    # Resolve the colors again when the plot preference changes.
    track = "#666666" if background.lightness() < 128 else "#aaaaaa"
    for slider in frame.findChildren(QSlider):
        slider.setStyleSheet(f"""
            QSlider::groove:vertical {{ width: 4px; background: {track}; }}
            QSlider::groove:horizontal {{ height: 4px; background: {track}; }}
            QSlider::handle {{ background: {foreground.name()}; border-radius: 6px; }}
            QSlider::handle:vertical {{ height: 12px; margin: 0 -4px; }}
            QSlider::handle:horizontal {{ width: 12px; margin: -4px 0; }}
            QSlider::handle:focus {{ background: palette(highlight); }}
        """)
        slider.setPalette(palette)

    for strip in frame.findChildren(QListView):
        bar = strip.horizontalScrollBar()
        bar.setStyleSheet(f"""
            QScrollBar:horizontal {{ background: {background.name()}; height: 12px; }}
            QScrollBar::handle:horizontal {{
                background: {track}; min-width: 24px; margin: 2px; border-radius: 4px;
            }}
            QScrollBar::handle:horizontal:hover {{ background: {foreground.name()}; }}
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: none; }}
        """)


class ThemedPlotWidget(pg.PlotWidget):
    """Keep plot colors in sync with the current preference."""

    colors_changed = Signal()

    def theme_controls(self, frame: QWidget) -> None:
        """Style only the controls embedded in this plot, independently of the OS."""
        frame.setAutoFillBackground(True)
        _apply_control_palette(frame)
        self.colors_changed.connect(lambda: _apply_control_palette(frame))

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
