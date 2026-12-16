from PySide6.QtWidgets import QLabel, QLayout, QVBoxLayout, QWidget

from app.feature.filter.filter_controls import FilterControls
from app.shared.view_helpers import style_title_labels


class FilterView(QWidget):
    """Edit the recording filters alongside the active analysis tab."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Filter options")

        settings_title = QLabel(self.windowTitle())
        settings_title.setObjectName("title_filter_settings")
        self.filter_controls = FilterControls()

        layout = QVBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        layout.addWidget(settings_title)
        layout.addWidget(self.filter_controls)
        style_title_labels(self)
