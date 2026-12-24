"""Light plot controls, independent of the desktop theme."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QListView, QSlider, QWidget


def style_plot_controls(frame: QWidget) -> None:
    """Match the plot background across the controls and their shared corner."""
    palette = frame.palette()
    role = QPalette.ColorRole
    for surface in (role.Window, role.Base, role.Button):
        palette.setColor(surface, Qt.GlobalColor.white)
    for text in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(text, Qt.GlobalColor.black)

    frame.setAutoFillBackground(True)
    frame.setPalette(palette)

    # The transparent border gives each 12 px dot a 24 px drag target.
    # Extend the groove by that border so the visible dot reaches both ends.
    for slider in frame.findChildren(QSlider):
        slider.setCursor(Qt.CursorShape.PointingHandCursor)
        slider.setStyleSheet("""
            QSlider:vertical { min-width: 24px; }
            QSlider:horizontal { min-height: 24px; }
            QSlider::groove { background: #aaaaaa; }
            QSlider::groove:vertical { width: 4px; margin: -6px 0; }
            QSlider::groove:horizontal { height: 4px; margin: 0 -6px; }
            QSlider::handle {
                background-color: black; background-clip: padding;
                border: 6px solid transparent; border-radius: 12px;
            }
            QSlider::handle:vertical { height: 12px; margin: 0 -10px; }
            QSlider::handle:horizontal { width: 12px; margin: -10px 0; }
            QSlider::handle:focus { background-color: #383838; }
            QSlider::handle:hover { background-color: #707070; }
            QSlider::handle:pressed { background-color: #181818; }
            QSlider::handle:disabled { background-color: #bdbdbd; }
            QSlider::groove:disabled { background: #e4e4e4; }
        """)
        slider.setPalette(palette)

    for strip in frame.findChildren(QListView):
        bar = strip.horizontalScrollBar()
        bar.setCursor(Qt.CursorShape.PointingHandCursor)
        bar.setAttribute(Qt.WidgetAttribute.WA_Hover)
        bar.setStyleSheet("""
            QScrollBar:horizontal { background: white; height: 16px; }
            QScrollBar::handle:horizontal {
                background: #888888; min-width: 24px; margin: 3px 2px; border-radius: 5px;
            }
            QScrollBar::handle:horizontal:hover { background: #555555; }
            QScrollBar::handle:horizontal:pressed { background: #181818; }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
            QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: none; }
        """)
